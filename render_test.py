from pathlib import Path
from PIL import Image, ImageDraw
import subprocess

base = Path(__file__).resolve().parent
horse = Image.open(base / 'assets/General_Admission.png').convert('RGBA').resize((64, 64), Image.Resampling.NEAREST)
plush = Image.open(base / 'assets/plush.png').convert('RGBA').resize((64, 64), Image.Resampling.NEAREST)
cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pixel_format', 'rgb24', '-video_size', '640x480', '-framerate', '30', '-i', '-', '-i', str(base / 'assets/Go.wav'), '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-movflags', '+faststart', str(base / 'race-test.mp4')]
with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
    for frame in range(150):
        image = Image.new('RGB', (640, 480), '#245b20')
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((24, 150, 616, 330), radius=80, fill='#c7b48c')
        image.paste(plush, (530, 208), plush)
        image.paste(horse, (40 + min(frame, 120) * 4, 208), horse)
        draw.text((24, 24), 'ROOTERS RING - UPLOAD TEST', fill='white')
        process.stdin.write(image.tobytes())
    process.stdin.close()
    if process.wait():
        raise RuntimeError('Video encoding failed')
if (base / 'race-test.mp4').stat().st_size >= 10 * 1024 * 1024:
    raise RuntimeError('Test video exceeds safe upload size')
