# Kokoro model files

Place the optional Kokoro ONNX assets here for packaged builds:

- `kokoro-v1.0.fp16.onnx`
- `voices-v1.0.bin`

These binary files are intentionally not committed because the model is larger
than GitHub's regular file size limit. For local development you can also set:

```powershell
$env:KOKORO_MODEL_PATH="C:\tmp\kokoro_test\kokoro-v1.0.fp16.onnx"
$env:KOKORO_VOICES_PATH="C:\tmp\kokoro_test\voices-v1.0.bin"
```
