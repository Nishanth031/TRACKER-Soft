# Face fixture provenance

Files:
- `face_256.png`: 256x256 crop for the landmark parity test. sha256 `a5d7d0981cd9ab35e562c5dde7578311b3cd6c1daf865fe46a66c899a0a6c3e1`.
- `face_frame.png`: 640x360 frame for the detector test (the portrait scaled by 0.2 on a flat grey background, face about 85 x 119 px). sha256 `04a7617d04f6a8d0ffc5004d7eb7c4d472f48c2be47caea49135a3022bfa7785`.
- `facemesh_reference.npz`: reference landmarks from Google's `face_landmarks_detector.tflite` for `face_256.png`. sha256 `43c87ebc5bcf19cb44c89b1e9403e3b68f46cf0383ade64b3c82c609b12087cf`. The owner generated it by hand on 2026-12-02 from `scripts/regenerate_facemesh.md`. Versions stored inside the file: `tf_version` = `2.22.0`, `tflite_sha256` = `c7d54204ce0448474c7f3fa9af494787c0965cbdd6f20fc72867e43046bd43d5`. Command, run from a work directory outside the repo with `make_reference.py` as given in that document:

```
uv run --no-project --python 3.12 --with tensorflow==2.22.0 --with "numpy<2.2"   python -I make_reference.py face_landmarks_detector.tflite   tests/fixtures/face/face_256.png tests/fixtures/face/facemesh_reference.npz
```

Subject: official NASA astronaut portrait of Chris Cassidy, a public figure photographed by a NASA photographer (Josh Valcarcel) in the course of NASA work. It is not a private person and not the project owner.

Source:
- Commons file page: https://commons.wikimedia.org/wiki/File:Chris_Cassidy_-_Official_NASA_Astronaut_Portrait_in_EMU_(cropped).jpg
- Original on Flickr (NASA account): https://www.flickr.com/photos/nasa2explore/49747304058/
- Fetched 2026-12-02 through the Wikimedia Commons API as a 1280 px wide rendition. sha256 of that JPEG: `76c44252f3a850e55ad1e62752e467abe35a4139babc3b3e8d3fb397980f649a`.

Licence evidence:
- A work of the US federal government has no copyright, 17 U.S.C. 105.
- Commons lists the file as "Public domain", `Copyrighted = False`, author recorded as a NASA photographer.
- The Flickr page lists "United States Government Work" and the public domain dedication.
- NASA's media usage page (https://www.nasa.gov/nasa-brand-center/images-and-media/) says NASA still images and related media "generally are not subject to copyright in the United States". Read on 2026-12-02. NASA also asks that the image not imply endorsement; this fixture is test data only.

Transform: crop of the downloaded image at x 250..980, y 120..850, resized to 256x256 with area interpolation (`face_256.png`). For the frame, the whole image resized by 0.2 and pasted at x=180 on a 640x360 canvas filled with RGB (88, 92, 96). Both were produced by a throwaway script outside the repo, using OpenCV, and written as PNG at maximum compression.

If the owner objects to using this portrait, swap it for another public-domain NASA portrait and regenerate the reference.
