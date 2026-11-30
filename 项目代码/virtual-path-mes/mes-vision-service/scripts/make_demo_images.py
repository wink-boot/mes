"""生成锂电池极片表面模拟图（v2，更接近真实产线图）。

相比 v1 增加的真实感要素：

- 多尺度分形噪声（agglomerate 团粒 + 涂布条纹 + 低频厚度不均）
- 石墨颗粒椭球纹理（随机朝向、大小分层）
- 压光（calendering）留下的细密平行轧痕
- 镜头暗角（vignetting）+ 逐张机位/焦距漂移
- 传感器噪声：读出噪声 + 光子散粒噪声（随亮度变化）
- 轻微失焦与 JPEG 压缩质感
- 金属集流体露出的高光

用法（在 mes-vision-service 目录下）::

    .venv/Scripts/python scripts/make_demo_images.py --out demo-images

输出::

    demo-images/normal/   正常极片
    demo-images/defect/   各类缺陷

注意：这仍是合成数据。它能验证流程、帮助建立参数直觉，但真实产线必须用实际
图片重新建档 —— 真实极片的纹理与光照远比合成图复杂。
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy.ndimage import gaussian_filter

# 极片底色（石墨负极涂层：深灰，略偏中性）
BASE_RGB = (72, 70, 68)


# --------------------------------------------------------------------------
# 纹理基础
# --------------------------------------------------------------------------


def _fractal_noise(rng: np.random.Generator, size: int, octaves: int = 4) -> np.ndarray:
    """多尺度分形噪声（标准差归一化），用于涂布厚度不均与团粒分布。"""
    field = np.zeros((size, size), dtype=np.float32)
    amplitude = 1.0
    total = 0.0
    for octave in range(octaves):
        sigma = size / (2.0 ** (octave + 2))
        noise = gaussian_filter(rng.normal(0, 1, (size, size)).astype(np.float32), sigma)
        noise /= max(float(noise.std()), 1e-6)
        field += noise * amplitude
        total += amplitude
        amplitude *= 0.55
    return field / total


def _particle_texture(rng: np.random.Generator, size: int) -> np.ndarray:
    """石墨颗粒：不同粒径、随机朝向的椭圆，模拟活性物质团粒。

    大颗粒柔和（离焦），小颗粒锐利；整体只产生 ±6 灰阶的细微起伏。
    """
    canvas = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(canvas)

    # 三层粒径：粗团粒 / 中等颗粒 / 细粉
    layers = (
        (int(size * size / 5200), size * 0.020, 34),
        (int(size * size / 1400), size * 0.009, 52),
        (int(size * size / 420), size * 0.004, 70),
    )
    for count, radius, contrast in layers:
        for _ in range(max(1, count)):
            cx = rng.uniform(0, size)
            cy = rng.uniform(0, size)
            rx = radius * rng.uniform(0.55, 1.5)
            ry = rx * rng.uniform(0.45, 1.0)
            angle = rng.uniform(0, 180)
            value = int(rng.integers(128 - contrast // 2, 128 + contrast // 2))
            # 画旋转椭圆：用短线段叠加近似，避免额外依赖
            steps = 14
            cos_a, sin_a = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            points = []
            for step in range(steps + 1):
                theta = 2 * math.pi * step / steps
                ex, ey = rx * math.cos(theta), ry * math.sin(theta)
                points.append((cx + ex * cos_a - ey * sin_a, cy + ex * sin_a + ey * cos_a))
            draw.polygon(points, fill=value)

    texture = np.asarray(canvas.filter(ImageFilter.GaussianBlur(size * 0.0018)), dtype=np.float32)
    return (texture - 128.0) / 128.0


def _calender_marks(rng: np.random.Generator, size: int) -> np.ndarray:
    """压光轧痕：极细的平行线，方向接近水平但有微小偏角。"""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    angle = math.radians(rng.uniform(-4.0, 4.0))
    proj = xx * math.sin(angle) + yy * math.cos(angle)
    period = rng.uniform(2.6, 4.2)
    phase = rng.uniform(0, 2 * math.pi)
    marks = np.sin(proj / period * 2 * math.pi + phase)
    # 轧痕强度沿画面缓慢变化（压力不均）
    envelope = 0.55 + 0.45 * _fractal_noise(rng, size, octaves=2)
    return marks * envelope


def _vignette(size: int, strength: float) -> np.ndarray:
    """镜头暗角。"""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = cy = (size - 1) / 2.0
    radius = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (size * 0.72)
    return 1.0 - strength * np.clip(radius, 0, 1.4) ** 2


def _base_texture(rng: np.random.Generator, size: int) -> np.ndarray:
    """合成一张正常极片底图（float32 HxWx3，0..255）。"""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)

    # 1) 涂层厚度不均（低频）+ 团粒分布（中频）
    thickness = _fractal_noise(rng, size, octaves=4) * 4.5
    mottle = _fractal_noise(rng, size, octaves=5) * 2.2

    # 2) 石墨颗粒
    particles = _particle_texture(rng, size) * 5.5

    # 3) 压光轧痕
    marks = _calender_marks(rng, size) * rng.uniform(0.5, 1.4)

    # 4) 大尺度光照梯度（机位/光源差异）
    grad = (xx / size - 0.5) * rng.uniform(6, 13) + (yy / size - 0.5) * rng.uniform(4, 9)

    field = thickness + mottle + particles + marks + grad

    # 5) 整体亮度与色温漂移（模拟批次/白平衡差异）
    brightness = rng.uniform(-6.0, 6.0)
    tint = rng.uniform(-3.5, 3.5, size=3).astype(np.float32)
    gain = rng.uniform(0.96, 1.04, size=3).astype(np.float32)

    image = np.empty((size, size, 3), dtype=np.float32)
    for channel in range(3):
        image[:, :, channel] = (BASE_RGB[channel] + field + brightness + tint[channel]) * gain[channel]

    # 6) 暗角
    image *= _vignette(size, rng.uniform(0.10, 0.22))[:, :, None]
    return image


def _add_tab_edge(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """极片边缘/极耳：亮金属露出 + 阴影过渡，位置随机。"""
    size = image.shape[0]
    x0 = int(size * rng.uniform(0.82, 0.91))
    width = int(rng.integers(2, 5))
    image[:, x0 : x0 + width, :] = np.clip(
        image[:, x0 : x0 + width, :] + rng.uniform(26, 46), 0, 255
    )
    image[:, x0 + width : x0 + width + int(size * 0.018), :] = np.clip(
        image[:, x0 + width : x0 + width + int(size * 0.018), :] - rng.uniform(8, 16), 0, 255
    )
    return image


def _sensor_and_optics(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """模拟成像链路：轻微失焦 + 传感器噪声 + 8bit 量化。"""
    size = image.shape[0]

    # 轻重不等的轻微失焦
    blurred = np.stack(
        [
            gaussian_filter(np.clip(image[:, :, c], 0, 255), rng.uniform(0.35, 0.85))
            for c in range(3)
        ],
        axis=2,
    )

    # 光子散粒噪声（与亮度相关）+ 读出噪声（固定）
    luminance = np.clip(blurred.mean(axis=2), 1, 255)
    shot_sigma = np.sqrt(luminance) * rng.uniform(0.22, 0.34)
    read_sigma = rng.uniform(1.1, 1.9)
    noise = rng.normal(0, 1, blurred.shape).astype(np.float32) * (
        shot_sigma[..., None] + read_sigma
    )
    return blurred + noise


# --------------------------------------------------------------------------
# 缺陷
# --------------------------------------------------------------------------


def _defect_scratch(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """划痕：细长线，两侧有毛刺与压痕阴影，露出金属时带高光。"""
    size = image.shape[0]
    canvas = Image.fromarray(np.clip(image, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(canvas)

    y0 = rng.uniform(0.18, 0.82) * size
    x0 = rng.uniform(0.06, 0.3) * size
    length = rng.uniform(0.32, 0.62) * size
    drift = rng.uniform(-8, 8)
    bright = rng.random() < 0.5

    if bright:
        color = tuple(int(c) for c in rng.integers(145, 205, size=3))
    else:
        color = tuple(int(c) for c in rng.integers(18, 48, size=3))

    # 主划痕
    draw.line([(x0, y0), (x0 + length, y0 + drift)], fill=color, width=int(rng.integers(3, 6)))
    # 毛刺
    for _ in range(int(rng.integers(4, 11))):
        t = rng.uniform(0, 1)
        bx = x0 + length * t
        by = y0 + drift * t
        draw.line(
            [(bx, by), (bx + rng.uniform(-10, 10), by + rng.uniform(-6, 6))],
            fill=color,
            width=1,
        )

    result = gaussian_filter(np.asarray(canvas, dtype=np.float32), sigma=(0.7, 0.7, 0))
    # 把划痕压进底图（避免浮在表面）
    alpha = 0.85
    return image * (1 - alpha) + result * alpha


def _defect_dark_spot(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """暗斑：掉料/析锂，形状不规则，中心深、边缘羽化。"""
    size = image.shape[0]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = rng.uniform(0.22, 0.72) * size
    cy = rng.uniform(0.22, 0.76) * size
    radius = rng.uniform(0.055, 0.12) * size

    # 用高频噪声扰动半径，得到撕裂状的不规则边界（真实掉料不会那么圆）
    perturb = _fractal_noise(rng, size, octaves=5)
    perturb /= max(float(np.abs(perturb).max()), 1e-6)
    # 基础形状做成椭圆，长短轴随机
    aspect = rng.uniform(0.65, 1.0)
    angle = rng.uniform(0, math.pi)
    dx = (xx - cx) * math.cos(angle) + (yy - cy) * math.sin(angle)
    dy = -(xx - cx) * math.sin(angle) + (yy - cy) * math.cos(angle)
    dist = np.sqrt((dx / aspect) ** 2 + (dy * aspect) ** 2) + perturb * radius * 0.85
    mask = np.clip((radius - dist) / (radius * 0.16), 0.0, 1.0)
    mask = gaussian_filter(mask, radius * 0.035)

    drop = rng.uniform(42, 66)
    return image - mask[..., None] * drop


def _defect_pinhole(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """针孔：极小的亮斑（露基材），有轻微光晕。"""
    size = image.shape[0]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    for _ in range(int(rng.integers(1, 4))):
        cx = rng.uniform(0.12, 0.76) * size
        cy = rng.uniform(0.12, 0.82) * size
        radius = rng.uniform(0.006, 0.017) * size
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        core = np.clip((radius - dist) / max(radius * 0.45, 0.8), 0.0, 1.0)
        halo = np.clip((radius * 2.4 - dist) / (radius * 2.4), 0.0, 1.0) ** 2 * 0.22
        boost = rng.uniform(85, 135)
        image = image + (core * boost + halo * boost * 0.4)[..., None]
    return image


def _defect_streak(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """涂布条纹：纵向厚涂/漏涂带，边缘有厚边。"""
    size = image.shape[0]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    cx = rng.uniform(0.18, 0.72) * size
    width = rng.uniform(0.012, 0.024) * size
    # 真实涂布条纹基本沿走带方向直线延伸，只有极轻微偏摆
    wobble = rng.uniform(0.002, 0.007) * size
    period = rng.uniform(140, 260)
    center = cx + np.sin(yy / period * 2 * math.pi + rng.uniform(0, 2 * math.pi)) * wobble
    dist = np.abs(xx - center)

    body = np.clip((width - dist) / (width * 0.7), 0.0, 1.0)
    # 边缘过渡要窄：条纹在 Resize(256) 后还要保留足够对比度
    body = gaussian_filter(body, width * 0.10)
    # 条纹两侧的厚边（涂布边缘堆积）
    edge = np.clip(1.0 - np.abs(dist - width) / (width * 0.35), 0.0, 1.0) * 0.4

    darken = rng.uniform(32, 44)

    # 长波形的宽条纹在 Resize(256) 后会被深层特征明显削弱，真实条纹通常有一道
    # 更锐利的中心筋（涂布间隙处膜的断裂线），这里补上以保证形态与可检出性都接近产线。
    core_width = max(1.2, width * 0.18)
    core = np.clip((core_width - dist) / core_width, 0.0, 1.0)
    core = gaussian_filter(core, 0.5)

    return (
        image
        - body[..., None] * darken
        - core[..., None] * rng.uniform(14, 22)
        + edge[..., None] * rng.uniform(5, 10)
    )


def _defect_wrinkle(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """褶皱：不规则走向的平行波纹，区域边界羽化。"""
    size = image.shape[0]
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    angle = rng.uniform(0, math.pi)
    proj = xx * math.cos(angle) + yy * math.sin(angle)
    # 波长沿投影缓慢变化，避免机械式等距
    period = rng.uniform(12, 22) * (1.0 + 0.18 * _fractal_noise(rng, size, octaves=2))
    phase = np.cumsum(1.0 / period, axis=1) * 2 * math.pi
    wave = np.sin(phase + rng.uniform(0, 2 * math.pi))

    x0, x1 = sorted([rng.uniform(0.10, 0.32) * size, rng.uniform(0.62, 0.86) * size])
    y0, y1 = sorted([rng.uniform(0.14, 0.36) * size, rng.uniform(0.62, 0.86) * size])
    feather = size * 0.07
    region = (
        np.clip((xx - x0) / feather, 0, 1)
        * np.clip((x1 - xx) / feather, 0, 1)
        * np.clip((yy - y0) / feather, 0, 1)
        * np.clip((y1 - yy) / feather, 0, 1)
    )
    region = gaussian_filter(region, feather * 0.35)

    amplitude = rng.uniform(9, 16)
    field = wave * amplitude * region
    return image + field[..., None]


def _defect_peel(image: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """掉粉/起皮：片状脱落，形状有棱角，脱落处露出更亮的基材。"""
    size = image.shape[0]
    canvas = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(canvas)
    cx = rng.uniform(0.25, 0.7) * size
    cy = rng.uniform(0.25, 0.72) * size
    base_r = rng.uniform(0.045, 0.09) * size

    # 按角度顺序取半径，保证多边形不自相交（否则会画成空心轮廓）
    count = int(rng.integers(8, 14))
    angles = np.sort(rng.uniform(0, 2 * math.pi, count))
    radii = base_r * rng.uniform(0.6, 1.3, count)
    points = [
        (cx + r * math.cos(theta), cy + r * math.sin(theta))
        for r, theta in zip(radii, angles, strict=True)
    ]
    draw.polygon(points, fill=255)

    mask = gaussian_filter(np.asarray(canvas, dtype=np.float32) / 255.0, base_r * 0.06)

    # 脱落处露出集流体：整体提亮，中心最亮，边缘保留涂层残余
    lift = rng.uniform(34, 58)
    core = gaussian_filter(mask, base_r * 0.18)
    core = core / max(float(core.max()), 1e-6)

    # 只有一侧边缘出现卷边的暗影（涂层被掀起的背面）
    shadow = np.clip(gaussian_filter(mask, base_r * 0.07) - mask, 0.0, 1.0)
    shadow = gaussian_filter(shadow, base_r * 0.02)
    shadow /= max(float(shadow.max()), 1e-6)

    return image + (mask * lift * (0.55 + 0.45 * core))[..., None] - shadow[..., None] * rng.uniform(16, 28)


DEFECTS = {
    "scratch": _defect_scratch,
    "dark_spot": _defect_dark_spot,
    "pinhole": _defect_pinhole,
    "streak": _defect_streak,
    "wrinkle": _defect_wrinkle,
    "peel": _defect_peel,
}


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------


def _save(image: np.ndarray, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    array = np.clip(image, 0, 255).astype(np.uint8)
    Image.fromarray(array).save(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成锂电池极片模拟图")
    parser.add_argument("--out", default="demo-images", help="输出目录")
    parser.add_argument("--size", type=int, default=448, help="图片边长")
    parser.add_argument("--normal", type=int, default=24, help="正常样本数量")
    parser.add_argument("--per-defect", type=int, default=3, help="每种缺陷的数量")
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    out = Path(args.out).resolve()
    rng = np.random.default_rng(args.seed)

    print(f"生成 {args.normal} 张正常样本 -> {out / 'normal'}")
    for index in range(args.normal):
        image = _base_texture(rng, args.size)
        image = _add_tab_edge(image, rng)
        image = _sensor_and_optics(image, rng)
        _save(image, out / "normal" / f"normal_{index:02d}.png")

    print(f"生成 {len(DEFECTS)} 类缺陷，每类 {args.per_defect} 张 -> {out / 'defect'}")
    for name, defect_fn in DEFECTS.items():
        for index in range(args.per_defect):
            image = _base_texture(rng, args.size)
            image = _add_tab_edge(image, rng)
            image = defect_fn(image, rng)
            image = _sensor_and_optics(image, rng)
            _save(image, out / "defect" / f"{name}_{index + 1:02d}.png")

    print("\n完成。使用方式：")
    print(f"  1. 把 {out / 'normal'} 下全部图片作为正常样本上传并训练")
    print(f"  2. 用 {out / 'defect'} 下的图片检测，应判为 NG")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
