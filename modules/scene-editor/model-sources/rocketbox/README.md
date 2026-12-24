# Rocketbox avatar conversion source

This recipe converts `Male_Adult_01` from Microsoft Rocketbox commit `0943055db6ec570bcef9f2c8b41c9e5467c808f9`. The specific library grant is in the upstream README (“The library of avatars is now released under MIT License”), with the complete Microsoft MIT notice in `LICENSE.md`.

The public source manifest at `web/public/models/source-catalog/rocketbox-adult/source-manifest.json` lists every source URL, byte length and SHA-256. Download those exact files preserving their relative paths into an external source directory. Verify hashes before converting. Original FBX/TGA files, the packed Blender project and the complete PNG GLB stay outside the repository/runtime package.

Use the approved Blender 4.5.18 LTS build `4b433dc91dcc`, after checking the official archive and executable hashes in `tools/blender/`:

```powershell
blender.exe --background --factory-startup --python convert_rocketbox.py -- C:/external/rocketbox-source
```

Use the complete lossless PNG GLB (29,969,512 bytes) for the source catalog and asset pipeline. The asset limit is now 128 MiB and the complete modeling package limit is 256 MiB. Do not recompress textures to fit the previous limit. The historical JPEG88 preview report is retained only as an explicitly superseded record; it is not the source-catalog GLB or a production asset.

For an editable animated source, run `tools/blender/prepare_person.py` with the digest-pinned `tools/blender/profiles/rocketbox-workbench.json` in the approved Blender process owner. It preserves the original mesh, 80 bones, weights and complete packed images, converts the reviewed -Y forward basis to +X, and authors three explicitly labeled in-place design cycles. Output is a distinct compressed `.blend`, not an overwrite of the original. Modeling export then independently verifies exact used texture pixels/resolutions, animation duration and joint positions in both GLB and FBX. FBX action namespaces and Blender 4.5 action slots are explicit, never selected by fuzzy name matching.

These cycles are newly authored motion assets, not motion capture, gait calibration, CARLA animation or Run evidence. Publish only the exact reviewed complete delivery through the platform asset service; native skeleton compatibility and behavior remain separate runtime gates.

The final candidate must separately pass the platform GLB validator and independent Blender/Three reads. Reports and full MIT attribution accompany the public candidate. No CARLA blueprint, collision behavior, animation control or physical precision is certified by this conversion.
