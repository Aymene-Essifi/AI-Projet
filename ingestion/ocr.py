from __future__ import annotations

import shutil
import subprocess


class TesseractOCR:
    """Run the local Tesseract executable on a rendered PNG page."""

    def __init__(
        self,
        *,
        language: str = "fra+eng",
        executable: str | None = None,
        timeout_seconds: int = 30,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")
        resolved_executable = executable or shutil.which("tesseract")
        if resolved_executable is None:
            raise FileNotFoundError(
                "Tesseract was not found. Install it locally or provide its path."
            )
        self._executable = resolved_executable
        self._language = language
        self._timeout_seconds = timeout_seconds

    def __call__(self, image_bytes: bytes) -> str:
        result = subprocess.run(
            [
                self._executable,
                "stdin",
                "stdout",
                "-l",
                self._language,
        ],
            input=image_bytes,
            capture_output=True,
            timeout=self._timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                f"Tesseract failed with exit code {result.returncode}: "
                f"{message[:300]}"
            )
        return result.stdout.decode("utf-8", errors="replace").strip()
