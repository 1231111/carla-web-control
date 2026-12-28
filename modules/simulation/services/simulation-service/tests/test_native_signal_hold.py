"""Native timing group custody fixtures; no whole-group freeze or fake phase restore."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from application.runtime.native_signal_hold import NativeSignalHold,timing_manifest
from application.runtime.execution_kernel import ExecutionError


def fixture(shared=False):
    writes=[];pending=[]
    actors={}
    carla=NS(TrafficLightState=NS(Red="Red",Yellow="Yellow",Green="Green",Off="Off"))
    for identity,pole in ((11,2),(14,1),(15,0)):
        actor=NS(id=identity,is_alive=True,type_id="traffic.traffic_light",state="Red",elapsed=8.,
            get_opendrive_id=lambda identity=identity:str(948+identity),get_pole_index=lambda pole=pole:pole)
        actor.timing={"red":2.,"green":10.,"yellow":3.}
        actor.get_state=lambda actor=actor:actor.state
        actor.get_elapsed_time=lambda actor=actor:actor.elapsed
        actor.is_frozen=lambda:False
        for state in ("red","green","yellow"):
            setattr(actor,"get_"+state+"_time",lambda state=state,actor=actor:actor.timing[state])
            def write(value,state=state,actor=actor):
                writes.append((actor.id,state,value));pending.append((actor.id,state,value))
            setattr(actor,"set_"+state+"_time",write)
        actors[identity]=actor
    for actor in actors.values():actor.get_group_traffic_lights=lambda:list(actors.values())
    world=NS(get_actor=lambda identity:actors.get(identity))
    selected=actors[11]
    manifest=timing_manifest(selected)
    hold=NativeSignalHold({"nativeBinding":{"nativeActorId":11}},manifest,world,carla,lambda:None)
    def advance():
        for identity,state,value in pending:
            actors[identity].timing[state]=value
            if shared:actors[14].timing[state]=value
        pending.clear()
        for actor in actors.values():actor.elapsed+=.05
        return NS(frame=101,timestamp=NS(elapsed_seconds=5.05))
    return hold,actors,writes,advance


def test_real_native_elapsed_and_remaining_horizon_extend_only_selected_light_then_restore_exact_group_timings():
    hold,actors,writes,advance=fixture()
    before=deepcopy(hold.before)
    requested=hold.request("red",20.,NS(frame=100),"red-hold")
    assert requested["holdHorizonS"]==pytest.approx(28.1)
    assert requested["timingWritten"] and len(writes)==3 and {row[0] for row in writes}=={11}
    confirmed=hold.confirm(advance())
    assert confirmed["confirmed"] and confirmed["actual"]["timings"]["red"]==pytest.approx(28.1)
    assert confirmed["otherGroupStatesWritten"] is False and not confirmed["freezeWritten"]
    hold.request_restore();snapshot=advance();restored=hold.confirm_restore(snapshot)
    assert restored["timingsRestored"] and restored["before"]==before
    assert actors[11].timing=={"red":2.,"green":10.,"yellow":3.}
    assert not restored["elapsedPhaseRestored"] and restored["freezeWritten"] is False


def test_shared_controller_timing_side_effect_is_detected_and_changed_group_values_are_restored():
    hold,actors,writes,advance=fixture(shared=True)
    hold.request("red",20.,NS(frame=100),"red-hold")
    with pytest.raises(ExecutionError,match="未声明的组timing"):
        hold.confirm(advance())
    hold.request_restore();snapshot=advance()
    assert hold.confirm_restore(snapshot)["timingsRestored"]
    assert actors[14].timing=={"red":2.,"green":10.,"yellow":3.}


def test_timing_reads_cannot_hide_actual_signal_state_or_native_phase_change():
    hold,actors,_,advance=fixture()
    hold.request("red",20.,NS(frame=100),"red-hold")
    snapshot=advance();actors[11].state="Green"
    with pytest.raises(ExecutionError,match="状态回读不符"):
        hold.confirm(snapshot)


def test_preparation_protects_native_internal_phase_with_explicit_full_scene_horizon():
    hold,actors,writes,advance=fixture()
    hold.request_preparation_horizon(30.)
    receipt=hold.confirm_preparation_horizon(advance())
    assert receipt["timingWritten"] and receipt["requestedHorizonS"]==pytest.approx(38.1)
    assert actors[11].timing==pytest.approx({"red":38.1,"green":38.1,"yellow":38.1})
    assert actors[14].timing=={"red":2.,"green":10.,"yellow":3.}
    assert receipt["elapsedPhaseRestored"] is False and receipt["otherGroupStatesWritten"] is False
