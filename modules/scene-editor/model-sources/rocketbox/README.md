# Rocketbox avatar conversion source

This recipe converts `Male_Adult_01` from Microsoft Rocketbox commit `0943055db6ec570bcef9f2c8b41c9e5467c808f9`. The specific library grant is in the upstream README (“The library of avatars is now released under MIT License”), with the complete Microsoft MIT notice in `LICENSE.md`.

The public source manifest at `web/public/models/source-catalog/rocketbox-adult/source-manifest.json` lists every source URL, byte length and SHA-256. Download those exact files preserving their relative paths into an external source directory. Verify hashes before converting. Original FBX/TGA files, the packed Blender project and the complete PNG GLB stay outside the repository/runtime package.

Use the approved Blender 4.5.18 LTS build `4b433dc91dcc`, after checking the official archive and executable hashes in `tools/blender/`:

```powershell
blender.exe --background --factory-startup --python convert_rocketbox.py -- C:/external/rocketbox-source
python encode_preview_textures.py C:/external/rocketbox-source
```

The Python image step uses Pillow. It retains all image dimensions, skinning and non-image buffer payloads. Two opaque base-color images use JPEG quality 88 with chroma subsampling; this is explicitly lossy. Other images use lossless PNG and decoded-pixel equality is checked. No texture, mesh or bone is removed. The final GLB must remain within the unchanged 16 MiB upload limit.

The final candidate must separately pass the platform GLB validator and independent Blender/Three reads. Reports and full MIT attribution accompany the public candidate. No CARLA blueprint, collision behavior, animation control or physical precision is certified by this conversion.
