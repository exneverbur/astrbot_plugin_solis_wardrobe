"""One-shot BiRefNet worker: 1024x1024 RGB on stdin, one byte per mask pixel on stdout."""
import sys


def main():
    import numpy as np
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    session = ort.InferenceSession(sys.argv[1], sess_options=opts, providers=["CPUExecutionProvider"])
    pixels = sys.stdin.buffer.read()
    if not pixels:  # Model validation only.
        return
    rgb = np.frombuffer(pixels, dtype=np.uint8).reshape(1024, 1024, 3).astype(np.float32)
    rgb /= 255.0
    rgb -= np.array([0.485, 0.456, 0.406], dtype=np.float32)
    rgb /= np.array([0.229, 0.224, 0.225], dtype=np.float32)
    tensor = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None])
    output = session.run([session.get_outputs()[-1].name], {session.get_inputs()[0].name: tensor})[0]
    pred = np.asarray(output, dtype=np.float32).squeeze()
    if pred.shape != (1024, 1024) or not np.isfinite(pred).all():
        raise ValueError("Invalid BiRefNet output")
    if float(pred.min()) < -0.05 or float(pred.max()) > 1.05:
        pred = 1.0 / (1.0 + np.exp(-np.clip(pred, -30.0, 30.0)))
    pred -= pred.min()
    pred /= max(float(pred.max()), 1e-6)
    sys.stdout.buffer.write((pred * 255.0).astype(np.uint8).tobytes())


if __name__ == "__main__":
    main()
