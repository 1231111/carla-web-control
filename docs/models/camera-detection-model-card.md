# Camera image detector

The adapter supports pinned official Megvii YOLOX Nano and YOLOX-S COCO ONNX models on RGB camera images. The upgraded application configuration selects YOLOX-S/640 with four bounded CPU intra-op threads; actual deployment is separate from this source-code default. The existing API process has not loaded the upgrade and still reports Nano. Model inference does not consume Actor labels, bounding boxes, distances or semantic camera data, and never generates synthetic detections. An explicitly separate, source-bound self-exclusion stage uses the current ego's measured bounding box and rigid camera mount only to remove matching vehicle predictions. This geometry is never published as a detected object or used to supply labels, confidence or distance.

## Approved model upgrade, 2026-12-04

| Item | YOLOX-S profile |
|---|---|
| Profile / name | `yolox_s` / `YOLOX-S COCO` |
| Official release | Same Megvii `0.1.1rc0` release as the Nano baseline |
| Download | https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx |
| SHA-256 | `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063` |
| Size / license | 35,858,002 bytes / Apache-2.0, existing YOLOX-LICENSE.txt |
| Input / output | 1×3×640×640 float32 / 1×8400×85 raw, not already decoded |
| Preprocessing | Same BGR 0–255, top-left letterbox fill 114, strides 8/16/32 |
| Thresholds | Confidence .35, class-aware IoU NMS .45, eight actual road classes |
| Provider / threads | CPUExecutionProvider, inter-op 1; configurable intra-op 1–4 |

`model_profiles.py` fixes artifact identity, geometry, output format and thresholds. Parent and worker validate hash independently and verify the startup handshake including dimensions/provider/decode/threshold/thread configuration. Missing or mismatched selected artifacts are explicit faults, with no automatic fallback or relabeling. The main app reads `AISTAR_CAMERA_MODEL` (default `yolox_s`) and `AISTAR_CAMERA_INTRA_THREADS` (default `4`); explicit `yolox_nano` preserves the baseline. Low-level `CameraDetector()` and saved-image CLIs keep their explicit Nano/one-thread defaults for historical reproducibility. Snapshot and paired-image metadata report the selected verified profile rather than hard-coded Nano identifiers.

On the whole saved 2560×1440 image, the front pedestrian goes from Nano candidate .072951 (not published) to S .649359 (published above the unchanged .35 threshold). The user's cropped screenshot gives .200256→.77672. No extra crop, Actor truth or threshold reduction was used in these model comparisons. The four convenience images are development samples, not an independent accuracy set; these scores are not accuracy, recall or mAP.

CPU single-thread S median on the front-person image was 1074.8ms; two threads 419.4ms; four threads 263.7ms/P95 284.0ms in five warmed samples. Other original-image four-thread median was 179.7ms. Timings include preprocessing/model/decode/NMS but exclude IPC/JPEG/HTTP/display and are not 5Hz or sustained performance certification. No CUDA provider is installed in the current inference environment; no GPU acceleration is claimed. Original camera resolution/configured Hz and the latest-only bounded queue remain unchanged.

See `docs/verification/model-upgrade-2026-12-04/` for original hashes, raw/decode evidence, per-run timings, previews, real subprocess regression and actual deployment boundary. Dataset review/split validation has been prepared, but there is no reviewed independent dataset, training checkpoint or PyTorch environment; no fine-tuning or threshold calibration has been performed.

## Retained Nano baseline

| Item | Pinned artifact |
|---|---|
| Model | YOLOX Nano, COCO 80 classes |
| Official release | https://github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0 |
| Download | https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_nano.onnx |
| SHA-256 | `c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d` |
| Size | 3,659,407 bytes |
| License | Apache-2.0; accompanying `YOLOX-LICENSE.txt`, copyright Megvii |
| Runtime | ONNX Runtime 1.23.2 CPUExecutionProvider, NumPy 2.2.6, existing Pillow |
| Input | 1×3×416×416 float32, BGR 0–255, top-left letterbox fill 114 |
| Output | 1×3549×85; decode strides 8/16/32, objectness×class score, class-aware NMS |
| Thresholds | confidence 0.35; IoU NMS 0.45; maximum 100 detections |

The deployed road display only publishes these eight actual COCO predictions: `person`, `bicycle`, `car`, `motorcycle`, `bus`, `truck`, `traffic light`, and `stop sign`. Filtering is applied after selecting the model's best class for each candidate. An unsupported winning class is discarded; it is not renamed to a supported runner-up or a generic obstacle. In particular, trains, animals, furniture and indoor objects are excluded from the default road output. The original `class_id/label/confidence/bbox` remain available, with additive `category/display_label` metadata:

| COCO label | category | display_label |
|---|---|---|
| person | pedestrian | 行人 |
| bicycle | two_wheeler | 自行车 |
| car | vehicle | 汽车 |
| motorcycle | two_wheeler | 摩托车 |
| bus | vehicle | 公交车 |
| truck | vehicle | 卡车 |
| traffic light | traffic_light | 交通灯 |
| stop sign | traffic_sign | 停车标志 |

COCO has no traffic-cone, barrier or generic road-obstacle class. This adapter cannot claim to recognize those objects, arbitrary CARLA Actors or every obstruction. Supporting them needs validated additional model classes/weights and evaluation; neither Actor truth nor a fabricated label fills that gap. `traffic light` is a predicted object box, not an accepted red/yellow/green-state classifier.

Input scaling is model preprocessing, not a change to CARLA camera resolution, source FPS or video quality. Output boxes are transformed back to the actual source image size. `distance_m` is null: this monocular detector has no calibrated ranging input. Class labels and confidence are actual network predictions and can be wrong; confidence is not certified probability or precision.

The official model's preprocessing uses BGR image values, as the Megvii OpenCV demo/ValTransform. CARLA provides BGRA, decoded with Pillow `BGRX` into RGB, then explicitly reordered to BGR for the model. No ImageNet mean/std or 0–1 normalization is added. This differs from some other YOLOX exports; replacing the model requires revalidating preprocessing and decode format rather than reusing the filename.

## Runtime isolation and provenance

The `camera_detector.py` bridge itself imports neither NumPy nor ONNX Runtime. A dedicated `camera_worker.py` subprocess loads the model with one inter-op and a validated 1–4 intra-op threads. The API independently uses NumPy for vectorized LiDAR compatibility decoding; image preprocessing and inference remain isolated. A dispatcher holds at most one pending frame and one in-flight frame. Admission is limited to at most 5 Hz, drops obsolete pending frames, and reports actual processed Hz, skipped inputs, replaced frames and latency. Detection admission throttles before making an ownership byte copy. A configured 5Hz admission limit is not a claim of measured inference throughput.

Self-exclusion projects the eight measured ego bounding-box corners through the actual rigid mount and camera intrinsics. It removes at most one vehicle prediction with high projected silhouette coverage and matching extent; nonvehicle predictions and partially overlapping leading vehicles remain. Ambiguous matching candidates, absent/invalid geometry, a near-plane intersection or a source mismatch retain predictions and report the limitation. Camera/parent/generation and geometry revision guard pending and in-flight work. Geometry is captured during camera creation or explicit existing-session handoff, without per-image RPCs or modified JPEG pixels. A projection filter is not an instance tracker or a guarantee of identifying fully overlapping vehicles.

Camera ID, parent ID and generation must match the active source before submission and publication. A source change clears pending results and previews; out-of-order results cannot overwrite the current frame. Detection age includes input queue and inference time, not only time since inference completion. No RPC or image inference occurs in ASGI/camera callback code.

The worker returns a JPEG of the exact source image used for inference at its full source dimensions: a 2560×1440 camera image produces a 2560×1440 JPEG. Only model preprocessing uses a 416×416 letterbox. `preview_width/preview_height` equal the original `image_width/image_height`; JPEG quality remains 85. The main driving view can display this image with the corresponding saved detection metadata, but must never place delayed boxes over a different live-video frame. The parent retains at most twelve source-bound JPEGs for at most two seconds since publication. This bounded ring covers WS-to-HTTP scheduling delay under point-cloud load without building a playback queue; the page independently rejects measurement age above its unchanged two-second stop threshold; an absent or expired exact requested frame returns no image rather than substituting another frame. Changing camera, parent or generation clears the ring immediately.

The page must keep an in-flight request when a newer detection frame arrives from the same source. Once the JPEG is received, the page can show it with the exact detection snapshot used to request it, then request the newest frame. Requiring a downloaded JPEG to equal a continuously advancing latest frame can starve the display even when matching image/box pairs are available. Source changes and disconnects must still cancel and clear old content.

## Verification and limits

`camera-detection-verification-2026-12-03/` records one actual existing CARLA 2560×1440 MJPEG image and real model output. The stream transport did not expose its CARLA frame number, so the standalone report does not invent one. A separate process test labels its supplied image as a saved-image fixture and verifies source IDs, requested frame metadata and same-frame preview, not live synchronization.

This is a baseline COCO detector, not an accepted automotive perception model. No dataset-specific accuracy, night/weather performance, completeness, depth, tracking or closed-loop driving safety has been established. Model runtime status and zero detections are valid outcomes; a model/worker error is explicitly `fault`, never a successful empty result. Replacing model weights is rejected unless the pinned hash is updated through a reviewed artifact change.

The focused camera suite has 19 checks after the road-display change. It covers all eight allowed classes, rejecting unsupported best predictions even with a high road-class runner-up, original-resolution JPEG output from the actual inference subprocess, source/frame matching, twelve-frame and two-second image retention limits, latest-only input, model pinning and worker deadlines. These saved-image/process checks do not prove the current live CARLA session or automotive detection accuracy. Historical saved CLI figures under `camera-detection-verification-2026-12-03/` retain their original output and are not rewritten as new runtime evidence.

Reproduce download: `.venv312/Scripts/python.exe backend/infrastructure/perception/download_model.py`.

Reproduce saved-image inference: `.venv312/Scripts/python.exe backend/infrastructure/perception/verify_image.py --input docs/models/camera-detection-verification-2026-12-03/input.jpg --output docs/models/camera-detection-recheck`.
