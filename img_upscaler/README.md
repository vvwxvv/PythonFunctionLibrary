# ImgUpscalerApp

src/worker.py – TinyImgApp background upscale worker ======================================================= UpscaleWorker runs Real-ESRGAN in a QThread.

## Source

- Repo: https://github.com/vvwxvv/ImgUpscalerApp
- Module: upscaler_worker.py
- Support modules: real_esrGAN_upscaler.py

## Dependencies

- absl-py==2.4.0
- addict==2.4.0
- altgraph==0.17.5
- basicsr==1.4.2
- certifi==2026.4.22
- charset-normalizer==3.4.7
- colorama==0.4.6
- contourpy==1.3.3
- cycler==0.12.1
- facexlib==0.3.0
- filelock==3.29.0
- filterpy==1.4.5
- fonttools==4.63.0
- fsspec==2026.4.0
- future==1.0.0
- gfpgan==1.3.8
- grpcio==1.81.1
- idna==3.15
- ImageIO==2.37.3
- Jinja2==3.1.6
- kiwisolver==1.5.0
- lazy-loader==0.5
- llvmlite==0.47.0
- lmdb==2.2.1
- Markdown==3.10.2
- MarkupSafe==3.0.3
- matplotlib==3.11.0
- mpmath==1.3.0
- networkx==3.6.1
- numba==0.65.1
- numpy==1.26.4
- opencv-python==4.11.0.86
- packaging==26.2
- pefile==2024.8.26
- pillow==11.3.0
- platformdirs==4.10.0
- protobuf==7.35.1
- pyinstaller==6.20.0
- pyinstaller-hooks-contrib==2026.5
- pyparsing==3.3.2
- PyQt5==5.15.11
- PyQt5-Qt5==5.15.2
- PyQt5_sip==12.18.0
- python-dateutil==2.9.0.post0
- pywin32-ctypes==0.2.3
- PyYAML==6.0.3
- realesrgan==0.3.0
- requests==2.34.2
- scikit-image==0.26.0
- scipy==1.17.1
- six==1.17.0
- sympy==1.14.0
- tb-nightly==2.21.0a20251023
- tensorboard-data-server==0.7.2
- tifffile==2026.3.3
- torch==2.12.1+cpu
- torchaudio==2.11.0+cpu
- torchvision==0.27.1+cpu
- tqdm==4.68.3
- typing_extensions==4.15.0
- urllib3==2.7.0
- waitress==3.0.2
- Werkzeug==3.1.8
- yapf==0.43.0

## Entry

def run(self) -> None:
        _log.info("Worker started: %d file(s) → %s", self._total, self.output_dir)

        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            msg = f"Cannot create output folder:\n{self.output_dir}\n{exc}"
            _log.error(msg)
            self.error.emit(msg)
            return

        self.progress.emit(0, self._total)

        # Install tile interceptors for the full duration of the job
        with _TileCapture(self._emit_tile)