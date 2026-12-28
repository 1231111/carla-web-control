"""Transparent reference candidates for reproducible integration experiments.

These simple methods are not qualified autonomous-driving products. They read
only the selected exam inputs: Euclidean lidar clustering, local GNSS map
projection, stop-aware route following and bounded proportional control.
No ground-truth target interface is present. Fixed health packets are handled
only under the explicitly tagged health-fixture Run.
"""
from __future__ import annotations

from array import array
import hashlib
import json
import math
from pathlib import Path
import sys
from urllib.parse import urlsplit

HERE=Path(__file__).resolve().parents[1]
if (HERE/"cluster_runtime").is_dir(): sys.path.insert(0,str(HERE))
else: sys.path.insert(0,str(HERE.parents[3]))
from cluster_runtime.exam_contracts import output_header
from cluster_runtime.transport import Endpoint


def data(frame,key,default=None): return frame["inputs"].get(key,{}).get("data",default)
def vec(x=0.,y=0.,z=0.): return {"x":x,"y":y,"z":z}
def distance(a,b): return math.sqrt(sum((a[k]-b[k])**2 for k in "xyz"))


class ReferenceCandidate:
    def __init__(self,archive_config=None):
        self.archive=None; self.previous={}; self.sequence=0
        self.archive_config=archive_config

    def binary(self,frame,observation):
        reference=observation["data"]
        uri=urlsplit(reference["uri"])
        if uri.scheme=="urn" and frame["runId"]=="health-fixture" and observation.get("fixture") is True:
            return b""
        if uri.scheme!="artifact" or uri.netloc!=frame["runId"] or uri.path!="/blobs/"+reference["sha256"]:
            raise ValueError("unsupported or cross-Run sensor reference")
        if self.archive is None:
            if self.archive_config is None: raise ValueError("candidate requires explicit read-only sensor source configuration")
            import ssl
            cfg=json.loads(Path(self.archive_config).read_bytes())
            context=ssl.create_default_context(cafile=cfg["caFile"])
            context.load_cert_chain(cfg["certFile"],cfg["keyFile"])
            self.archive=Endpoint(cfg["url"],context,Path(cfg["tokenFile"]).read_text(encoding="ascii").strip())
        raw=self.archive.request("GET",f"/internal/v1/exam/runs/{frame['runId']}/blobs/{reference['sha256']}",
                                 accept="application/octet-stream",timeout=min(10.,frame["deadlineMs"]/1000),max_bytes=64*1024*1024)
        if len(raw)!=reference["bytes"] or hashlib.sha256(raw).hexdigest()!=reference["sha256"]: raise ValueError("sensor bytes failed content verification")
        return raw

    def perception(self,frame):
        if "lidar_points" not in frame["inputs"]: raise ValueError("reference perception requires selected lidar_points")
        observation=frame["inputs"]["lidar_points"]
        raw=self.binary(frame,observation)
        points=array("f"); points.frombytes(raw)
        if sys.byteorder!="little": points.byteswap()
        if len(points)%4: raise ValueError("invalid xyzi record")
        ego=data(frame,"ego_state")
        if ego is None:
            if frame["runId"]=="health-fixture": return []
            raise ValueError("world-coordinate reference requires selected ego_state")
        mount=observation.get("extrinsics",{"position":vec(),"orientation":{"yaw":0.,"pitch":0.,"roll":0.}})
        yaw=mount["orientation"]["yaw"]
        if abs(mount["orientation"].get("pitch",0))>.01 or abs(mount["orientation"].get("roll",0))>.01:
            raise ValueError("reference clustering supports level lidar mount only")
        groups={}
        # Remove points at road height using the declared mount. This is a
        # geometric assumption, not a semantic truth label or a learned model.
        for i in range(0,len(points),4):
            x,y,z,_=points[i:i+4]
            if not all(math.isfinite(v) for v in (x,y,z)): raise ValueError("nonfinite points")
            if not .35<z+mount["position"]["z"]<4. or x*x+y*y>60**2 or x*x+y*y<2**2: continue
            cell=(math.floor(x/1.5),math.floor(y/1.5))
            groups.setdefault(cell,[]).append((x,y,z))
        clusters=[]
        while groups:
            key=next(iter(groups)); queue=[key]; values=[]
            while queue:
                a=queue.pop(); values.extend(groups.pop(a,[]))
                for dx,dy in ((0,1),(1,0),(-1,0),(0,-1)):
                    b=(a[0]+dx,a[1]+dy)
                    if b in groups and b not in queue: queue.append(b)
            if len(values)>=4: clusters.append(values)
        objects=[]; current={}
        for values in clusters:
            minimum=[min(v[i] for v in values) for i in range(3)]
            maximum=[max(v[i] for v in values) for i in range(3)]
            size=[max(.1,maximum[i]-minimum[i]) for i in range(3)]
            if max(size[:2])>12: continue
            center=[(minimum[i]+maximum[i])/2 for i in range(3)]
            bx=math.cos(yaw)*center[0]-math.sin(yaw)*center[1]+mount["position"]["x"]
            by=math.sin(yaw)*center[0]+math.cos(yaw)*center[1]+mount["position"]["y"]
            heading=ego["orientation"]["yaw"]
            position=vec(ego["position"]["x"]+math.cos(heading)*bx-math.sin(heading)*by,
                         ego["position"]["y"]+math.sin(heading)*bx+math.cos(heading)*by,
                         ego["position"]["z"]+center[2]+mount["position"]["z"])
            previous=min(self.previous.items(),key=lambda pair:distance(position,pair[1]["position"]),default=None)
            if previous is not None and distance(position,previous[1]["position"])<2. and previous[0] not in current:
                identity,old=previous; dt=frame["simTimeSec"]-old["time"]
                velocity={k:(position[k]-old["position"][k])/dt if dt>0 else 0. for k in "xyz"}
            else:
                self.sequence+=1; identity="cluster-"+str(self.sequence); velocity=vec()
            current[identity]={"position":position,"time":frame["simTimeSec"]}
            category="pedestrian" if max(size[:2])<1.8 and size[2]>.6 else "vehicle"
            objects.append({"id":identity,"category":category,"confidence":.5,"positionM":position,
                            "dimensionsM":vec(*size),"headingRad":heading,"velocityMps":velocity})
        self.previous=current
        return objects[:256]

    def localization(self,frame):
        gps=data(frame,"gnss"); imu=data(frame,"imu")
        geo=data(frame,"map_lanes",{}).get("georeference")
        if geo is None:
            if frame["runId"]!="health-fixture": raise ValueError("selected map georeference required")
            return {"pose":{"positionM":vec(),"orientationRad":vec()},"velocityMps":vec(),"confidence":0.}
        a,b=geo["latitudePerMeterEast"],geo["latitudePerMeterNorth"]
        c,d=geo["longitudePerMeterEast"],geo["longitudePerMeterNorth"]
        determinant=a*d-b*c
        if abs(determinant)<1e-15: raise ValueError("singular map projection")
        lat,lon=gps["latitudeDeg"]-geo["latitudeDeg"],gps["longitudeDeg"]-geo["longitudeDeg"]
        position=vec((lat*d-b*lon)/determinant,(a*lon-lat*c)/determinant,gps["altitudeM"]-geo["altitudeM"])
        yaw=math.remainder(math.pi/2-imu["compassRad"],2*math.pi)
        old=self.previous.get("localization"); dt=frame["simTimeSec"]-old["time"] if old else 0
        velocity={k:(position[k]-old["position"][k])/dt if dt>0 else 0. for k in "xyz"}
        self.previous["localization"]={"position":position,"time":frame["simTimeSec"]}
        return {"pose":{"positionM":position,"orientationRad":vec(z=yaw)},"velocityMps":velocity,"confidence":.5}

    def ego(self,frame):
        localization=data(frame,"localization_pose")
        if localization: return {"position":localization["pose"]["positionM"],"orientation":{"yaw":localization["pose"]["orientationRad"]["z"]},"speedMps":math.sqrt(sum(v*v for v in localization["velocityMps"].values()))}
        value=data(frame,"ego_state")
        if value is None: raise ValueError("selected ego state or upstream localization required")
        return value

    def route_progress(self,frame,route,position,label):
        """Project onto segment progress and keep monotonic progress per Run."""
        if len(route)==1:return [route[0]],0.
        lengths=[distance(a,b) for a,b in zip(route,route[1:])]
        cumulative=[0.]
        for length in lengths:cumulative.append(cumulative[-1]+length)
        candidates=[]
        for index,(a,b,length) in enumerate(zip(route,route[1:],lengths)):
            if length<=1e-9:continue
            delta={axis:b[axis]-a[axis] for axis in "xyz"}
            fraction=max(0.,min(1.,sum((position[axis]-a[axis])*delta[axis] for axis in "xyz")/(length*length)))
            projected={axis:a[axis]+fraction*delta[axis] for axis in "xyz"}
            candidates.append((distance(position,projected),cumulative[index]+fraction*length))
        if not candidates:raise ValueError("nondegenerate route segments required")
        progress=min(candidates)[1]
        identity=(frame.get("runId","fixture"),frame.get("vehicleId","fixture"),label,
                  tuple(tuple(point[axis] for axis in "xyz") for point in route))
        progress=max(progress,self.previous.get(identity,0.))
        self.previous[identity]=progress
        def sample(along):
            along=max(0.,min(cumulative[-1],along))
            index=next((i for i in range(len(lengths)) if along<=cumulative[i+1] and lengths[i]>1e-9),len(lengths)-1)
            fraction=(along-cumulative[index])/lengths[index] if lengths[index]>1e-9 else 1.
            return {axis:route[index][axis]+fraction*(route[index+1][axis]-route[index][axis]) for axis in "xyz"}
        remaining=cumulative[-1]-progress
        lookahead=min(cumulative[-1],progress+max(2.,self.ego(frame)["speedMps"]*1.5))
        forward=[sample(progress)]
        if remaining>1e-6:forward.append(sample(lookahead))
        forward.extend(route[i] for i in range(1,len(route)) if cumulative[i]>lookahead+1e-6)
        return forward,remaining

    def planning(self,frame):
        ego=self.ego(frame); route=data(frame,"route_waypoints")
        if not route: raise ValueError("route required")
        speed=data(frame,"target_speed",2.)
        route,remaining_route=self.route_progress(frame,route,ego["position"],"planning-route")
        def in_path(obstacle):
            heading=ego["orientation"]["yaw"]
            dx=obstacle["positionM"]["x"]-ego["position"]["x"];dy=obstacle["positionM"]["y"]-ego["position"]["y"]
            forward=dx*math.cos(heading)+dy*math.sin(heading)
            lateral=-dx*math.sin(heading)+dy*math.cos(heading)
            return 0<forward<8 and abs(lateral)<1.5+obstacle["dimensionsM"]["y"]*.5
        if remaining_route<=.2 or any(in_path(o) for o in data(frame,"perception_objects",[])):
            speed=0.
        for signal in data(frame,"traffic_light_observation",[]):
            if signal["state"] not in {"red","yellow"}:continue
            for line in signal.get("stopLines",[]):
                a,b=line["start"],line["end"]
                yaw=math.radians(line["approachYawDeg"])
                mid={axis:(a[axis]+b[axis])*.5 for axis in "xy"}
                signed=(ego["position"]["x"]-mid["x"])*math.cos(yaw)+(ego["position"]["y"]-mid["y"])*math.sin(yaw)
                length2=(b["x"]-a["x"])**2+(b["y"]-a["y"])**2
                span=((ego["position"]["x"]-a["x"])*(b["x"]-a["x"])+(ego["position"]["y"]-a["y"])*(b["y"]-a["y"]))/length2
                heading_error=abs(math.remainder(ego["orientation"]["yaw"]-yaw,2*math.pi))
                if -30<=signed<=0 and 0<=span<=1 and heading_error<math.pi/4:
                    # A transparent 0.8m/s² kinematic approach targets a stop
                    # four metres before the map line. Native front-bumper
                    # clearance and frozen quality thresholds are evaluated
                    # independently; this candidate never reads their truth.
                    remaining=-signed-4.
                    cap=0. if remaining<=.2 else math.sqrt(2*.8*remaining)
                    speed=min(speed,cap)
        heading=ego["orientation"]["yaw"]
        trajectory=[{"timeSec":i*.5,"positionM":p,"headingRad":math.atan2(route[min(i+1,len(route)-1)]["y"]-p["y"],route[min(i+1,len(route)-1)]["x"]-p["x"]) if i+1<len(route) else heading,"speedMps":speed} for i,p in enumerate(route[:50])]
        return {"behavior":"stop" if speed==0 else "follow-route","trajectory":trajectory,"targetSpeedMps":speed}

    def control(self,frame):
        ego=self.ego(frame); target=data(frame,"target_speed",0.)
        plan=data(frame,"planning_trajectory")
        if plan: target=plan["targetSpeedMps"]
        delta=target-ego["speedMps"]
        steer=0.
        trajectory=plan["trajectory"] if plan else []
        point=None
        if trajectory:
            forward,remaining=self.route_progress(frame,[row["positionM"] for row in trajectory],ego["position"],"control-trajectory")
            if remaining>1e-6:
                point=forward[1] if len(forward)>1 else forward[0]
        if point:
            error=math.remainder(math.atan2(point["y"]-ego["position"]["y"],point["x"]-ego["position"]["x"])-ego["orientation"]["yaw"],2*math.pi)
            steer=max(-1.,min(1.,error*.8))
        return {"throttle":max(0.,min(.35,delta*.3)) if target>0 else 0.,"brake":1. if target<=0 else max(0.,min(1.,-delta*.3)),"steer":steer}

    def infer(self,frame):
        kind=frame["contractVersion"].split("/")[0]
        out=output_header(frame,kind)
        out["reason"]="transparent-reference-baseline; quality-unqualified"
        if kind=="perception": out["objects"]=self.perception(frame)
        elif kind=="localization": out.update(self.localization(frame))
        elif kind=="planning": out.update(self.planning(frame))
        elif kind=="control": out["control"]=self.control(frame)
        elif kind=="end_to_end":
            objects=self.perception(frame)
            ego=self.ego(frame)
            target=data(frame,"target_speed",0.)
            blocked=any(distance(obj["positionM"],ego["position"])<8 for obj in objects)
            out["control"]={"throttle":min(.25,max(0.,(target-ego["speedMps"])*.3)) if not blocked and target>0 else 0.,"brake":1. if blocked or target<=0 else 0.,"steer":0.}
        else: raise ValueError("cloud reference is owned by cloud_control service")
        return out


def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument("--sensor-source-config")
    options=parser.parse_args()
    candidate=ReferenceCandidate(options.sensor_source_config)
    for line in sys.stdin:
        frame=json.loads(line)
        try: output=candidate.infer(frame)
        except Exception as exc:
            output=output_header(frame,frame["contractVersion"].split("/")[0],"rejected",type(exc).__name__+": "+str(exc))
        print(json.dumps(output,allow_nan=False,separators=(",",":")),flush=True)


if __name__=="__main__": main()
