# Infinite Image · 全局生图

用自然语言生成或修改图片的 Codex 技能。支持多图合成、局部重绘、扩图、透明素材、同题变体和 GIF。可独立运行，也能沿用 PPT Master 的 OpenAI 兼容生图配置。

[安装与配置](#安装与配置) · [高级用法](references/usage.md) · [技能说明](SKILL.md) · [交互图册源码](gallery/index.html)

[![春日茶会，青花瓷杯和水彩蓝燕组成的横版海报](gallery/previews/cover.jpg)](gallery/11-poster.png)

## 春日茶会

从一只青花瓷杯和一只蓝燕开始，试着让同一组素材经历换视角、局部重绘、扩图和风格转换。点击图片可以查看原文件。下载仓库后，用浏览器打开 `gallery/index.html` 可拖动滑块比较原图和改图。

### 01　从两张素材开始

| 青花瓷杯 | 透明底燕子 | 垂直俯视 |
| :---: | :---: | :---: |
| [![水彩瓷杯和银杏叶](gallery/previews/cup.jpg)](gallery/02-cup.png) | [![透明背景的蓝燕](gallery/previews/swallow.jpg)](gallery/03-swallow.png) | [![正上方俯视茶杯](gallery/previews/overhead.jpg)](gallery/04-overhead.png) |
| PNG · 1024 × 1024 | PNG · 1024 × 1024 | PNG · 1024 × 1024 |

先生成带山水纹的青花瓷杯，指定金色茶汤和右下角的银杏叶。再单独画一只燕子，保留透明通道。方格仅用于预览。第三张使用茶杯原图，把镜头移到杯口正上方，椭圆杯口变为正圆。

**海报合成提示词**

> 右下方放图 1 的青花瓷杯，保留杯形、山水纹样和金色茶汤。把图 2 的蓝燕缩小，放在右上方。左侧留白，用深蓝色楷书写“春日茶会”四个字。保持米白纸上的轻盈水彩笔触。

[查看 1440 × 960 海报原图](gallery/11-poster.png)

### 02　只改一处，保留其余像素

<table>
<tr>
<td width="51%"><a href="gallery/05-maple.png"><img src="gallery/previews/leaf.gif" alt="银杏叶与枫叶版本的动态对比" width="100%"></a></td>
<td width="49%">
<b>把银杏叶换成枫叶</b>
<p>在原图右下角圈出 464 × 335 像素的矩形，覆盖叶片和投影。模型生成修改后的画面，脚本按选区在本地合成。逐像素比对确认，矩形外的像素完全一致。</p>
<p><code>--region 560,675,464,335</code></p>
<a href="gallery/02-cup.png">查看原图</a> · <a href="gallery/05-maple.png">查看枫叶版</a>
</td>
</tr>
</table>

| 茶汤上加一朵花 | 把插画转成摄影 | 提取商品主体 |
| :---: | :---: | :---: |
| [![茶汤上漂浮一朵白花](gallery/previews/jasmine.jpg)](gallery/15-jasmine.png) | [![窗边逆光下的瓷杯](gallery/previews/photo.jpg)](gallery/18-photo.jpg) | [![抠出茶杯与白花](gallery/previews/cutout.jpg)](gallery/19-cutout.webp) |
| PNG · 1024 × 1024 | JPEG · 896 × 1120 | WebP · 896 × 1120 |

用[灰度遮罩](gallery/tea-mask.png)限定茶汤表面的一块椭圆区域，加入一朵白花。再把水彩画改成窗边逆光下的静物照片，保留瓷杯、白花和银杏叶。最后移除木桌和叶片，得到可直接叠放的透明商品图。

### 03　向两侧延展画面

[![扩展画幅后左侧新增一枝白色茶花](gallery/previews/expand.jpg)](gallery/17-expand-final.png)

**茶花与青瓷 · PNG · 1792 × 1024**

左侧增加 640 像素，右侧增加 128 像素，原图区域的像素保持不变。[第一次扩图](gallery/10-expand.png)里的花枝越过了接缝，花朵被截断。第二次明确指定花枝的中心、宽度和留白，整枝花便落在新增区域内。成品还在本地清理了右侧的一小处叶柄残影。

### 04　同题变体与循环动图

| 山茶花 · 其一 | 山茶花 · 其二 | 蓝燕振翅 |
| :---: | :---: | :---: |
| [![水彩白山茶第一版](gallery/previews/bloom-1.jpg)](gallery/13-variant-01.png) | [![水彩白山茶第二版](gallery/previews/bloom-2.jpg)](gallery/13-variant-02.png) | [![八帧蓝燕振翅动图](gallery/16-flight-150ms.gif)](gallery/16-flight-150ms.gif) |
| PNG · 768 × 1024 | PNG · 768 × 1024 | GIF · 384 × 512 |

两张山茶花来自同一次请求。纸张底色和水彩笔触相近，花朵朝向、花蕾数量和枝叶疏密各有变化。蓝燕以透明素材为参考生成 8 帧动画，脚本把[原版](gallery/16-bird.gif)每帧的 120 毫秒调为 150 毫秒，帧内像素保持一致。

图册中的插画、摄影风格示例和燕子动画均由 AI 生成。网页中的两份燕子 GIF 按原画帧和时长重新编码，保留逐帧像素。

本组实测使用 `gpt-image-2.6-sunburst` 和 `low` 画质。按申请张数计算，含失败尝试共 19 张，保存了 13 份有效结果。不同服务支持的画质、透明背景和 GIF 参数可能不同。

## 安装与配置

需要 Python 3.10 或更高版本。将仓库放在用户技能目录中的 `infinite-image` 文件夹内，确保 `SKILL.md` 位于该文件夹根目录。以下示例使用 PowerShell。

```powershell
$skill = Join-Path $HOME '.codex/skills/infinite-image'
python -m pip install -r "$skill/requirements.txt"
$img = Join-Path $skill 'scripts/image.py'
python -B "$img" '清晨的水彩山景，左边留白' --ratio 16:9 --dry-run
```

`--dry-run` 只做本地预检，不读取凭据，也不发起生成请求。

如果已经在 `~/.ppt-master/.env` 配置了兼容接口，可以直接复用。该文件不存在时，脚本读取进程环境变量。请将真实地址和密钥保留在仓库之外。

| 变量名 | 用途 |
| --- | --- |
| `IMAGE_BACKEND` | 使用 `openai` 兼容协议 |
| `OPENAI_BASE_URL` | 生图服务的接口根地址，包含版本路径 |
| `OPENAI_API_KEY` | 与该服务配套的密钥 |
| `OPENAI_MODEL` | 服务提供的生图模型名称 |

```powershell
python -B "$img" --check
```

配置完成后，可以直接对 Codex 说“用这两张参考图做一张横版茶会海报”，也可以用 `$infinite-image` 显式调用。正式生成会将提示词和所选参考图发送给配置的服务，可能产生费用。用 `--max-images` 限制单次运行的申请张数。更多命令见[高级用法](references/usage.md)。

## 来源与许可

尺寸映射和 GIF 网格计算提取自 PPT Master 6.11.0。多张参考图、区域标注和批量生成的工作流参考了 Infinite Canvas。代码采用 [MIT 许可](LICENSE)，保留原作者版权声明。
