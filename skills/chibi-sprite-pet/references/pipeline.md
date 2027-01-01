# 生成流程、模型选型与提示词/抠图排障细节

本文件在需要**生成底图/动作表、写签名提示词、排查抠图或伪影问题**时阅读。精确锚点换算见 `atlas-and-anchors.md`，引擎接线与上线见 `engine-integration.md`。

## 1. 参考图准备（别让水印和涂鸦进模型）

真实参考图常来自截图/小红书/官图，带有灰色半透明水印、角标或装饰涂鸦。直接喂给模型会被当成角色的一部分学进去。

两种做法（按质量优先排序）：
1. **用户有干净参考图或官设图**：直接用。
2. **截图参考**：先做“保留角色本体连通域”清理，再作为生图参考输入（不要指望最终精灵图靠清理截图底色）：
   - 思路（来自生产 `clean-rider-refs.py`）：
     - RGB 转数组，计算 `sat = max(R,G,B) - min(R,G,B)`、`lum = mean(R,G,B)`。
     - 角色候选像素：`(lum < 165) | ((sat > 55) & (lum < 230))`（保留深描边与高饱和填色，排除浅灰水印与近白背景）。
     - 4-连通 BFS 找连通域，取最大块 bbox 外扩约 25px 作为主体范围；保留主体及中心落在该邻域内、面积 ≥120px 的附属连通块（接住分离的手/脚）。
     - 用 `MaxFilter(5) + GaussianBlur(1.0)` 柔化 2px 边缘后合成到**纯白 #FFFFFF 底**上，裁切非白 bbox 外扩 16px。
   - 再把这张清理过的白底参考喂给生图模型，让模型重绘成**无水印、干净贴纸风底图**。

**纯视觉描述（Subject / Desc）**：写清头型/角/鬃毛、眼睛颜色与形状、胸甲条纹/宝石、四肢与靴子颜色、腰带等外观特征，用英文括号补充细节。例（真实生效）：
- Tiga: `the cute chibi silver-and-red-violet armored hero character from the reference image (silver fin head crest, cream-yellow oval eyes, gold V chest stripes, blue round chest gem, red purple and silver suit)`
- Gomora: `the cute chibi brown horned kaiju monster from the reference image (big crescent twin horns on head, small nasal horn, amber eyes, spiky dark brown chest armor, sharp pale claws, thick segmented tail)`
更多示例在 `pose_packs.py` 的 `CHAR_EXAMPLES`。

## 2. 模型与通道选择（本机实测结论）

所有生图走火山引擎 Ark 接口：`POST https://ark.cn-beijing.volces.com/api/v3/images/generations`。
- 鉴权：`Authorization: Bearer <ARK_API_KEY>`。密钥只从环境变量 `ARK_API_KEY`、`ARK_ENV_FILE` 或 `--env-file` 读取（本机默认回退路径 `本地 .env 密钥文件（用环境变量 ARK_ENV_FILE 或 --env-file 指定路径）`）。**绝不把 key 写进脚本、skill 文档、日志或 git 仓库，也绝不打印 Authorization 头。**
- 代理：本机系统代理会导致火山接口卡住，`ark_client.py` 默认使用 `urllib.request.ProxyHandler({})` 直连（no_proxy=True）。
- 参考图传入方式：`image: "data:image/png;base64,..."`；返回 `response_format: "b64_json"`，`watermark: False`。

| 用途 | 推荐模型 | 关键参数 | 说明 |
|---|---|---|---|
| 底图（透明 RGBA） | `doubao-seedream-5-5-261028` | `size: '1024x1024', background: 'transparent', output_format: 'png'` | 假面骑士底图实测通过；要求正面直立对称、脚底并拢、双臂微张 |
| 8 套动作表（原生透明通道） | `doubao-seedream-5-0-flash-260915` | `size: '1536x1536', background: 'transparent', output_format: 'png'` | 假面骑士 32 帧实测通过；拿到手先查 alpha 极值确认真透明 |
| 底图/动作表（白底兜底，IP 友好） | `doubao-seedream-4-0-20260415` | `size: '1536x1536'`（base 用 1024x1024），**不传 background**，纯白 #FFFFFF 背景提示词 | 迪迦/哥莫拉/蜘蛛侠实测通过；HTTP 400 报 size 时按 `1536x1536 -> 2048x2048 -> 1024x1024` 自动回退 |

### IP 敏感拦截（`OutputImageSensitiveContentDetected`）
- Seedream 5.x 系列容易把“奥特曼 / 迪迦 / 蜘蛛侠”等 IP 判为敏感图而返回错误码 `OutputImageSensitiveContentDetected`。
- 实测解法：**换 `doubao-seedream-4-0-20260415` + 提示词完全不含 IP 名/商标名**（连 “Ultraman”“Spider-Man”“Kamen Rider” 都别写进英文提示词，只写外观颜色和部件形状）+ 白底模式。
- 模型 id 会随时间迭代或下线：若上述模型报 `ModelNotOpen` / `InvalidEndpointOrModel`，用 Ark 模型列表接口或 `--model` 覆盖选择同代 Seedream 模型，生成后重新检查透明通道/白底表现，不要默认新模型一定支持 `background: 'transparent'`（不支持时 payload 被忽略或报 400 就切到白底路线）。

## 3. 提示词结构（脚本已内置，不要手抄重写）

每个动作表 prompt = `Subject: <subject>. Same exact character in every cell.` + 规则块（V1 用 `RULES_V1`，V2 用 `RULES_V2`）+ 包动作描述。

### 规则块要点（全部已在 `pose_packs.py` 中原样保留）
- **严格 2×2 等分网格**（2 列 2 行，4 个等大正方形格），不要网格线、不要边框、不要序号/文字/logo/气泡/水印/漂浮星星装饰。
- 每格角色设计、头型、配色、头身比、描边粗细与参考图**完全一致**；同一组内头身大小一致（V1 高度约 66–68%、V2 约 72%，竖立脚底线约 86–87% 处）。
- 四周留白充足，**任何身体部位不得触碰或跨越中缝与图片外边框**（抠图时会向内缩进 5px 切格，贴边必被裁）。
- 透明模式：外围真正 RGBA 全透明、无投影；白底模式：**纯平涂白 `#FFFFFF`，明令禁止灰色棋盘格（fake transparency checkerboard）**。

### 各包画面方向与防特效约束（必须理解为什么这样写）
- `walk`：严格侧面朝右（侧脸轮廓和迈步方向都朝右）的 4 相位循环。
- `emotes`：正面 4 姿态 → `idle, sit, cheer, surprise`。
- `actions`：正面 4 姿态 → `dance-a, dance-b, wave, sleep`。
- `wall`：**吸附在画面左侧的“隐形左墙”上**（画墙就等于把线画进精灵图！）：身体竖直头朝上（不要横转 90 度），左手向左伸进空气，脚底线对齐；写明 NO vertical line / NO wall edge / NO rope。右墙由引擎镜像完成。
- `ceiling`：双拳握紧举过头顶握“隐形天花板”：头在拳头下方竖直，身体向下垂，NO bar / NO horizontal line / NO rope。**模型仍常画出单杠横杆**——生成后务必在预览图检查，出现横杆就单独重抽或用 `patch_pose.py` 换该格。
- `action-a`：`henshin`（地面变身站姿）+ `rider-kick, tumble, drag-held`（3 个腾空姿态：飞踢/扑击向右、受击翻滚、被拎衣领垂落）。怪兽可用 `pose_packs.py` 里的怪兽版 `action-a` 覆盖。
- `action-b`：`land-splat, land-daze, pet-blush, highfive`（趴地摔倒、摔晕坐地揉头、摸头害羞脸红、正面偏右击掌）。其中 land-splat 是扁宽横躺轮廓，归一化已按宽高上限处理。
- `signature`：`sig-0..3` 四格自定义。去掉形如 `(sig-game)` 的括号 slug（`strip_cell_tags` 自动做），防止模型把标签文字画出来。
  - 做光束/吐丝/爪击动作时，发射臂**向右伸直**，且**手里不能画出射线/蛛丝/光轮**（如 `NO web strand, NO white web line` / `NO slash lines, NO energy waves`）。否则发射点会被手外一坨画死的特效带偏，而且无法随目标转向。

## 4. 抠图、去伪影与尺寸归一化（`build_atlas.py` 自动完成）

- **切格**：从每张 2×2 图各格四周向内缩 5px 再抠（防相邻格溢出串色），结果 bbox 若仍贴着内缩边界（≤2px）记入 warnings。
- **透明模式抠图**：alpha < 18 清零；2 倍降采样上做 8 连通去孤岛（面积 < max(18, 最大连通块×0.4%) 的飞点删除）。
- **白底模式抠图**：背景候选 = 近白且低饱和（`min>226 且 max-min<26`，兼容假棋盘格浅灰块）；**从图片四边洪水填充（BFS）**只去掉与边缘相连的背景（保护角色内部浅色/白色眼睛不被挖空！）；再清除内部与边缘不连通的微小白色孤岛（<35px）与小色点孤岛。
- **细线/地面阴影去除（在 320 逻辑画布上进行）**：用水平/垂直连续像素游程（run length）找“细长横线/竖线”（宽 ≤14 且长 ≥20，且不在厚实体核心附近）与半透明长横影（alpha<60 且水平长 >100）清除，同时保留厚躯干。**只删水平/竖直直线，不会误删斜角或圆弧。**
- **孤立小连通域过滤**：8 连通块面积小于 max(130, 最大块×25%) 的删除（默认 `--min-part-ratio 0.25`）。若角色的尾巴尖/小耳朵在预览里被误删，调低 `--min-part-ratio`（如 0.1）重跑。
- **LANCZOS 缩放后 alpha < 12 清零**：消除重采样白边/光晕。

## 5. 常见翻车现象与对策对照表

| 现象 | 根因 | 处理 |
|---|---|---|
| 动作帧人物大小一抽一抽 | 每帧各自按自身 bbox 缩放 | 保持脚本默认统一基准 S（由 idle 高度推得），不要逐帧独立缩放 |
| 走路循环里人物左右乱漂/脚离地滑步 | 锚点不在脚底或 oy 不等于脚底 y | 地面姿势锚必须 oy=286（脚本已固定），预览图看脚底是否全压在红线 286 上 |
| 爬墙时身体悬空或插进墙里 | 爬墙手尖没对齐 X=64 或方向画反 | 确认 wall 包朝左墙画、预览洋红点在左手尖 X=64；异常格用 patch_pose.py 替换 |
| 光轮/激光/蛛丝从肩膀或腰里射出 | SPECIAL_POINTS 用默认 fallback 或挂错 pose | 用 --special-json 指定正确 pose 与 method，或显式给 {pose, point:{x,y}}（320 坐标），跑预览看绿色圆圈是否落在手上 |
| 天花板动作头顶多出单杠/绳子 | 生图模型不听 NO bar | 单独重抽 ceiling 包；只坏 1 格时用 patch_pose.py 从另一张好图替换该格 |
| 预览里白边发虚 | 白底放大后硬边外有浅色晕 | 尽量用透明底模型；若只能白底，保证角色有深色描边，或用 patch 时检查边缘 |
| 生图整张报敏感内容错误 | IP 名称触发审核 | 切 doubao-seedream-4-0-20260415 + --bg white + 去掉一切角色/IP 名称只写外观 |
