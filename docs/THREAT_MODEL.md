# Threat Model

## Assets

## Adversaries

## Mitigations

## Residual risks

## Not guaranteed

## Models (M3)

Threat: a swapped or poisoned ONNX file executes in a native runtime that has the camera in view.

Mitigations:
- Every model has a SHA-256 and size in `models/manifest.toml`. `vision/models.py` hashes the bytes and builds the session from those same bytes, so a file replaced after the check cannot be loaded. A mismatch or a pending entry aborts with `ModelIntegrityError`.
- Only ONNX files and the CPU execution provider are allowed. Pickle-based formats are banned by `scripts/check_binaries.py`.
- Models are fetched only by the developer script `scripts/fetch_models.py`, over HTTPS, and never by the app. It refuses a hash mismatch and refuses a redirect off HTTPS.
- CI and `focus-tracker verify` run the hash check.

Trust assumptions, stated plainly:
- YOLOX-Nano is trusted on first fetch (no upstream digest). Its hash was reviewed once and is recorded in ADR 0004.
- The face mesh ONNX is a single third-party uploader's tf2onnx conversion of Google's tflite. We pin its hash. An independent regeneration from Google's hash-pinned `.task` produced identical weights and identical outputs, which limits the risk of a modified graph, but the conversion is not bit-reproducible (tensor names differ). We trust Google's `.task` and tf2onnx. A parity test compares output with the tflite reference.
- YuNet's hash equals the Hugging Face LFS oid and the repository is MIT-licensed.
- Residual: a malicious ONNX that matches its hash because the pinned upstream was already malicious, and an ONNX Runtime parsing bug triggered by a pinned file. Both are outside what hashes can address.

## Worker process (M3)

Threat: a compromised dependency inside the worker (numpy, cv2, onnxruntime, or a model) reads camera frames and tries to send them out, write them to disk, or keep the camera on after the app has gone.

Mitigations:
- The worker is its own interpreter, `python -I -m focus_tracker.worker`, started with an argument list and no shell. It does not re-import the parent's `__main__`, so it inherits none of the parent's modules. An integration test launches it from a parent that has loaded urllib, http, ssl, email, asyncio, pathlib, numpy and cv2, and asserts the worker has none of the banned modules and no `pathlib`.
- The tripwire is installed before numpy, cv2 or onnxruntime are imported. It blocks `connect`, `connect_ex`, `sendto`, `sendmsg`, `create_connection`, `getaddrinfo`, `gethostbyname`, `gethostbyname_ex`, `gethostbyaddr` and `getnameinfo` on both `socket` and `_socket`, and it refuses to create any `socket.socket` or `_socket.socket` that is not `AF_UNIX`, including by wrapping an existing descriptor. Each entry point has its own test. A blocked attempt is counted and reported to the parent as the fixed status `network_attempt`. The worker's own transport is a pair of OS pipes, so it needs no socket.
- Nothing from the child is unpickled. Messages are length-prefixed, capped at 16384 bytes before the body is read, parsed as strict JSON and validated against the schema. The child's stderr is the null device and its crash handler sends a fixed status code only.
- The worker exits and releases the camera when the parent dies, hangs or closes the pipe: end of file on stdin, a changed parent id or a signalled parent handle, and a write that is not accepted within 2 s. An integration test hard-kills a parent and checks that the worker exits and releases within 5 s.
- Persistence probe: a full run is made with `builtins.open`, `io.open`, `cv2.imwrite`, `cv2.VideoWriter` and the numpy savers counted and refused, with an audit hook on every `open` event, and with listings of the temp directory, the data directory and the working directory compared before and after. `ndarray.tofile` is a method of an immutable C type and cannot be replaced; it opens its target through `builtins.open`, which is counted, and any file it leaves behind shows in the listings. The same probe is checked against a deliberate write to prove it notices one.

Bypasses that remain, stated plainly. The tripwire and the probes are guard rails against a careless or opportunistic dependency, not a sandbox:
- `ctypes` and `cffi` can call the OS socket and file functions directly. The worker imports `ctypes` itself (for the parent check on Windows), so it is loaded.
- Native extensions (the code inside cv2, onnxruntime and numpy, and anything an ONNX custom op could load) call the OS directly and never touch the Python-level socket or `open` functions. A native library that opens a socket or a file is not seen by the tripwire or the audit hook. The directory listings catch only files written inside the three watched directories.
- A subprocess started by the worker has its own interpreter or binary and no tripwire. The worker does not start one, but nothing enforces that at run time beyond code review and the AST tests.
- C-level socket constructors that return raw socket objects without calling a patched class (for example `_socket.socketpair` on POSIX) are not wrapped.
- `os.open` or `FileIO` with a write flag are seen by the audit hook but not refused.
- The operating system gives the worker the same file and network rights as the parent. Real isolation would need an OS sandbox (a job object, seccomp or an app container), which is out of scope.
- A parent `terminate()` or `kill()` of the worker, or a crash of the whole machine, skips the `finally` that releases the camera; the operating system closing the process's handles is what releases it.
