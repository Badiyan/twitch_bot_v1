from __future__ import annotations
import json
from pathlib import Path
import asyncio

async def make_stream_screenshot(channel: str, out_path: str) -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            "streamlink", "--json", f"twitch.tv/{channel}", "best",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await proc.communicate()
        if proc.returncode != 0:
            return False
        data = json.loads(out.decode("utf-8", errors="ignore"))
        hls = data.get("streams", {}).get("best", {}).get("url")
        if not hls:
            return False

        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        proc2 = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", hls, "-frames:v", "1", "-q:v", "2", out_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc2.communicate()
        return proc2.returncode == 0 and Path(out_path).exists()
    except Exception:
        return False
