"""Exact OpenDRIVE source shared between the isolated bench and the owned Run."""
import hashlib

TRACK = """<?xml version="1.0" encoding="UTF-8"?>
<OpenDRIVE>
  <header revMajor="1" revMinor="4" name="AW-HIL isolated dynamics pad" version="1.00"
          date="2026-12-14" north="100" south="-100" east="1200" west="0"/>
  <road name="Test pad" length="1200" id="7" junction="-1">
    <type s="0" type="rural"><speed max="80" unit="km/h"/></type>
    <planView><geometry s="0" x="0" y="0" hdg="0" length="1200"><line/></geometry></planView>
    <elevationProfile><elevation s="0" a="0" b="0" c="0" d="0"/></elevationProfile>
    <lanes><laneSection s="0">
      <left><lane id="1" type="driving" level="false"><width sOffset="0" a="100" b="0" c="0" d="0"/></lane></left>
      <center><lane id="0" type="none" level="false"/></center>
      <right><lane id="-1" type="driving" level="false"><width sOffset="0" a="100" b="0" c="0" d="0"/></lane></right>
    </laneSection></lanes>
  </road>
</OpenDRIVE>"""
TRACK_SHA256 = hashlib.sha256(TRACK.encode("utf-8")).hexdigest()
