---
name: chibi-sprite-pet
description: Create, patch, or add 2D chibi sprite-sheet web pets using image-model sprite sheets (Seedream on Volcengine Ark), alpha extraction, pose normalization, 4x8 sprite atlases with anchor metadata, and JS pet-engine integration. Use when generating chibi character sprite atlases, adding or removing characters in a web pet engine (such as the PersonalSite Kamen Rider / Tiga / Gomora pets), surgically fixing single bad poses, or wiring custom pet moves and FX hand points — not for the ChatGPT in-app Pets plugin (work-pets).
---

# Chibi Sprite Pet（2D Q 版精灵图表电子宠物）

把“给参考图 → 生图模型捏底图与动作包 → 抠图/归一化/算锚点 → 打包 4×8 精灵图集与元数据 → 接入 JS 桌宠引擎”的完整流程标准化。所有脚本都经过离线自测，生成阶段之外的脚本完全不调用网络。

## 先判断边界

- 适用：网页 2D Q 版电子宠物（shimeji / Webmeji 风格）、精灵图集（sprite atlas）驱动的桌宠角色新增、重绘、替换单帧、删除、自定义专属动作与激光/蛛丝等特效挂点。
- 不适用：ChatGPT 应用内置 Pets 插件（请用 `work-pets` 相关 skill）、GLB/VRM 3D 桌宠、纯 Canvas 矢量手搓小人（无精灵图）。
- **多会话并发环境**：PersonalSite 仓库本地工作区可能落后于 `origin/main` 且有其他会话未提交改动。**读代码一律以 `git fetch origin` 后的 `origin/main` 或独立 detached worktree 为准**，绝不要直接改脏工作区后 `git add -A` 推送（详见 `references/engine-integration.md`）。

## 六条核心铁律（最容易做错的地方）

1. **固定 32 个姿势槽位（`ATLAS_POSES`）与打包规格**：顺序固定，4 列 × 8 行，每格 **256×256**，整张 **1024×2048 RGBA WebP**（`quality=92, method=6`）。放在 `public/pets/<id>/atlas.webp`，引擎按 `/pets/<id>/atlas.webp` 加载。
2. **锚点在 320×320 逻辑坐标系，不在 256 像素格上**：`ox/320`、`oy/320` 是比例（对 256 格缩放不变）。`(ox, oy)` 表示**精灵图上映射到引擎 `(p.x, p.y)` 的那个点**：
   - 地面/站立/走路/坐姿/签名：锚在脚底中心 `{ox:160, oy:286}`（脚底放在 `GROUND_Y=286`）。
   - 爬墙（`wall-*`）：原图**朝左墙爬**（左手伸向左侧空气），锚在**贴墙手尖 X=64、脚底 Y=286**；引擎在右墙自动镜像 `ox→320-ox`。
   - 天花板（`ceil-*`）：拳头朝上握空气，锚在拳头接触顶线 `{ox:160, oy:14}`。
   - 空中动作（`rider-kick, tumble, drag-held`）：锚在身体轮廓中心 `(≈160, ≈168)`。
3. **`sig-0..3` 是共享槽位，不是固定动作**：每个角色的 4 个专属动作画在自己的 `signature` 包（对应 `sig-0..3`）里；动作含义由引擎里的 `sigKind`（`sigAct` 状态分支）决定。特效发射点存于 `SPECIAL_POINTS[id][name]`（同样是 **未镜像的 320 逻辑坐标**，引擎会随朝向自动镜像 x）。
4. **特效由代码画，绝不画进精灵图**：激光、光轮、蛛丝、绳子、天花板横杆、墙壁竖线、斩击刀光、烟尘**一律禁止出现在提示词画面里**（模型仍偶尔违规画横杆/绳线，必须靠预览图 QA 与 `patch_pose.py` 外科替换清掉）。
5. **尺寸一致性靠“干净底图 + 纯视觉描述 + 角色统一缩放基准 S”**：以 `idle` 高度为基准算 `S = target_h / idle_h` 并加宽高上限，**不要逐帧各自归一化高度**，否则走路/跳舞循环会一帧大一帧小。爬墙、天花板、空中包在 `S` 基础上用上限保护。参考图带水印/涂鸦时先清理再当底图参考。
6. **特效/签名姿势的提示词写法要配合挂点检测**：例如要算右手发射点（`right_hand`），签名格里的手要**清晰向右侧伸出**；胸口能量宝石检测（`blue_gem`）依赖蓝色/青色像素（`b>175 且 b-r>60 且 g>130`）。详细规范见 `references/atlas-and-anchors.md`。

## 快速工作流

所有脚本都在本 skill 的 `scripts/` 目录下。先设置一次路径（PowerShell 示例）：
```powershell
$SK = "$HOME/.codex/skills/chibi-sprite-pet/scripts"
```

### 1. 准备干净底图（角色唯一标准参考）
- 用角色正面直立、四肢略分开、无阴影无水印的底图做后续 8 张动作表的唯一参考（不要直接用截图水印图当参考）。截图水印清理与纯视觉描述写法见 `references/pipeline.md`。
- 生成透明底底图：
```powershell
python "$SK\generate_sheets.py" --make-base --char <id> --ref <用户参考图.png> --desc "<英文外观与风格描述>" --bg transparent --out <工作目录>/base/<id>.png
```
- 若角色涉及 IP 触发 `OutputImageSensitiveContentDetected`（常见于 Seedream 5.x 画奥特曼/蜘蛛侠）：改用 **`--bg white` + 模型 `doubao-seedream-4-0-20260415` + 纯视觉外观描述（不写商标/角色名）**。详见 `references/pipeline.md`。
- 人工确认底图外观满意（线条干净、无多余道具、透明通道真实）。

### 2. 设计 4 个专属签名动作（signature 包）
- 写 4 行英文描述（`Top-left cell: ...` / `Top-right cell: ...` / `Bottom-left cell: ...` / `Bottom-right cell: ...`），对应 `sig-0..3`，保存为 `sig.txt`（或 `--signature-text` 直接传入）。
- 若有激光/吐丝/爪击等发射特效：发射手向**右**伸直，写明 **NO beam / NO web line / NO slash lines / NO effects drawn**；模型不要在手里画武器文字或 logo。
- 参考 `pose_packs.py` 里现成的 `SIGNATURE_SPECS`（exaid/zzz/gavv/tiga/gomora 的真实签名提示词）。

### 3. 生成 8 套 2×2 动作包并 QA 重抽
- 8 个包：`walk, emotes, actions, wall, ceiling, action-a, action-b, signature`，各 4 格 = 32 姿势（映射见 `references/atlas-and-anchors.md`）。
- 先预演检查提示词（不联网、不需要 key）：
```powershell
python "$SK\generate_sheets.py" --char <id> --ref <base.png> --subject "<纯视觉角色描述>" --bg transparent --signature-file <sig.txt> --out <sheets目录> --dry-run
```
- 正式生成（去掉 `--dry-run`；密钥从环境变量 `ARK_API_KEY` 或 `--env-file` 读取）：
```powershell
python "$SK\generate_sheets.py" --char <id> --ref <base.png> --subject "<纯视觉角色描述>" --bg transparent --signature-file <sig.txt> --out <sheets目录> --workers 3
```
- 白底模式（模型 `doubao-seedream-4-0-20260415`）加 `--bg white`。输出会打印每包 QA：空格子、贴边、中缝污染警告。**只对有问题的包单独重抽**（`--packs <kind> --force`），不要全量重抽把满意的好帧刷坏。

### 4. 抠图、归一化、打包图集与锚点（不联网）
```powershell
# 奥特曼类含光线/宝石挂点可直接用预设：
python "$SK\build_atlas.py" --id <id> --sheets <sheets目录> --bg auto --special-preset tiga --out-atlas <输出目录>/<id>/atlas.webp --out-meta <输出目录>/<id>-build.json
# 无预设角色自定义挂点用 --special-json <spec.json>；纯地面动作可不带 special：
python "$SK\build_atlas.py" --id <id> --sheets <sheets目录> --bg auto --out-atlas <输出目录>/<id>/atlas.webp --out-meta <输出目录>/<id>-build.json
```
- **必须打开输出的 `*-atlas-preview.png` 逐格用眼睛检查**：32 格全部非空；洋红点落在脚底/贴墙手/顶拳/身体中心；走路朝右、爬墙朝左；无画蛇添足的横杆/绳线/棋盘格残留；同组帧大小一致。默认耗时约 30–60 秒/角色（纯 Python 连通域，免 scipy 依赖）。
- 预览里某几格有横杆、画坏了或想单独升级：**不要整只重建**（会覆盖已调好的锚点和手工修过的挂点），用 `patch_pose.py` 单格替换（保持原锚点不变、自动匹配旧姿势高度，详见 `references/atlas-and-anchors.md`）。
- 若小零件（尾巴/配件）在预览里消失了，把 `--min-part-ratio` 从默认 0.25 调小到 0.08–0.12 重跑。

### 5. 合并元数据并接入引擎
- 把验证通过的图集复制到隔离工作区的 `public/pets/<id>/atlas.webp`，合并锚点/挂点（自动保留其他角色，不手改整份 JSON）：
```powershell
node "$SK\merge_pet_meta.mjs" --meta <工作区>/app/_components/pet-engine/pet-atlas-meta.js --add <id>-build.json
```
- 删除角色用 `--remove <id1,id2>`（同时清理图集文件、roster 条目与引擎专属分支）。
- **引擎接线（roster、role、专属 sigKind 与特效绘制、碰撞规则、层叠与桌面端媒体查询）与上线步骤必须阅读 `references/engine-integration.md` 再动手。**

### 6. 验收与上线
- 离线脚本改动后随时跑回归：`python "$SK\selftest.py"`（零网络调用）。
- 本地浏览器验收：桌面（`1440×900` 等）检查 `.rpe-pet` 数量与 `data-rider-pet` 名单、图集 200、动作/特效挂点准确、对打/碰撞符合预期、切页后销毁且返回恢复；移动端（`390×844`）按现有规则 0 宠物；0 控制台报错。
- 上线：严格按 `references/engine-integration.md` 的**隔离 worktree 干净上线流程**推到 `origin/main` 让 Vercel 自动部署，再在正式域名实测确认。

## 脚本清单

| 脚本 | 作用 | 是否联网 |
|---|---|---|
| `pose_packs.py` | 32 姿势顺序、8 包提示词规则与模板（含 5 个现有角色签名示例） | 否 |
| `ark_client.py` | 火山 Ark 生图接口客户端（重试、size 回退、读 `ARK_API_KEY`） | 是（被调用时） |
| `generate_sheets.py` | 生底图 / 生成 8 套 2×2 动作表 / QA 检测 / `--dry-run` | 正式生成时联网 |
| `build_atlas.py` | 透明或白底抠图、归一化、锚点与特殊挂点、打包 WebP + 预览图 + build JSON | 否 |
| `patch_pose.py` | 单姿势外科式替换进现有图集（锚点不变、尺寸匹配旧帧、可更新挂点） | 否 |
| `merge_pet_meta.mjs` | 合并或移除 `pet-atlas-meta.js` 中角色的 anchors / special（保留其他角色） | 否 |
| `selftest.py` | 离线端到端自测（含透明/白底双链路与真实元数据合并副本测试） | 否 |

## 按需参考文档

- `references/pipeline.md`：参考图清理、模型与通道选型、IP 敏感词规避、提示词细则、抠图与去伪影故障对照表。需要生图、改提示词、处理抠图瑕疵时阅读。
- `references/atlas-and-anchors.md`：8 包 → 32 姿势完整映射表、320 锚点与 256 格子换算公式、`SPECIAL_POINTS` 检测算法、`patch_pose.py` 用法。需要改锚点、算挂点、做单格替换时阅读。
- `references/engine-integration.md`：PersonalSite 引擎文件地图、roster/role/碰撞/签名动作接线清单、本地测试台与 Playwright 验收、多会话干净 worktree 上线与回滚流程。改仓库代码或上线前必读。
