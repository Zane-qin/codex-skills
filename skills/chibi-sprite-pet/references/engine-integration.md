# PersonalSite 桌宠引擎集成、验收与多会话安全上线

## 1. 仓库文件地图与运行规则

以下路径均相对于 PersonalSite 仓库根目录（示例远端 https://github.com/Zane-qin/qin-zhengshuai-portfolio.git）：

| 文件 | 职责 |
|---|---|
| `public/pets/<id>/atlas.webp` | 角色精灵图集（1024×2048 RGBA WebP）。生产只按这个路径加载 |
| `app/_components/pet-engine/pet-atlas-meta.js` | 纯 ESM 元数据：ATLAS_COLS/ROWS、ATLAS_POSES、ATLAS_INDEX、POSE_ANCHORS、SPECIAL_POINTS。**一律用 merge_pet_meta.mjs 合并/删除，不整份手抄覆盖** |
| `app/_components/pet-engine/rider-pet-engine.js` | 框架无关纯 ESM 桌宠引擎（DOM + CSS transform + Canvas 特效层） |
| `app/_components/design-preview/rider-pet-lines.js` | 角色花名册 `BOTTOM_RIDER_META`（骑士基础角色）与 `EXTRA_HERO_META`（扩展英雄/怪兽），台词池、startShare 初始站位比例、speedRange |
| `app/_components/design-preview/BottomRiderPets.jsx` | React 挂载组件：characters = BOTTOM_RIDER_META + EXTRA_HERO_META，实例化 RiderPetEngine，卸载时 engine.destroy() |
| `app/_components/design-preview/EditorialHome.jsx` | 在首页渲染 BottomRiderPets（组件返回 null，把 overlay 挂到 body） |
| `next.config.js` | /pets/:path* 有独立缓存头；distDir 读 NEXT_DIST_DIR；生产环境对 /design-preview、/pocket-pet* 等跳回 / |

当前引擎关键机制（**以最新 origin/main 代码为准，以下供定位索引**）：
- **仅桌面端显示**：BottomRiderPets 的 matchMedia 为 `(min-width: 981px) and (min-height: 700px)`。移动端不出宠物，验收时必须同时测桌面有、移动端 0。
- **层叠关系**：pet overlay zIndex = 16（首页文案 12 之上、文件夹 20 和导航 30 之下）。overlay 挂在 document.body，路由切走必须靠组件卸载触发 engine.destroy() 清理干净（验收要查 .rpe-overlay 为 0）。
- **角色 role（meta.role，缺省为 'rider'）**：
  - `'rider'`：可在地面、左右侧墙（高度受 getSideWallCeilingY 工牌底线限制）、文件夹顶活动；受“地面保底配额”约束（_enforceGroundQuota 只作用于 _isRiderRole，即 role==='rider'）。
  - `'ultra' / 'kaiju'`：`_isGroundBound(p)` 返回 true → 只在地面活动（贴文件夹下方走过，不爬墙不爬文件夹），动作走 `_chooseGroundBoundNext`。
  - 新增自定义 role 前先看 _role/_isGroundBound/_isRiderRole/chooseNext/_petWallMinY/_enforceGroundQuota 的当前分支，避免落入未定义分支。
- **碰撞规则（_resolveGroundCollisions，每帧在 _updatePet/_updateVersus 后、_renderPet 前统一调用）**：三个假面骑士（role==='rider'）彼此独立、可自由重叠穿行（绝不进入碰撞数组）；只有 ultra 与 kaiju（如迪迦和哥莫拉）在地面且非技能/对打状态时做双向对称碰撞（含贴墙剩余位移转移、最小间距约束与柔和重决策）。用户曾明确要求这个规则，改碰撞前先确认是否又要改需求。
- **天花板**：默认 allowCeiling = false（用户明确不要挂天花板），ceil-* 图帧虽在图集里，但正常不会被调度；保留好它们是为了开启 allowCeiling 或兼容引擎。

## 2. 新增一个角色的接线清单

假设新角色 id 为 nova，精灵图与锚点已用前面流程做好：

1. **资产与元数据**（在干净隔离 worktree 里）：
   - 复制 atlas.webp 到 `public/pets/nova/atlas.webp`。
   - `node <skill>/scripts/merge_pet_meta.mjs --meta app/_components/pet-engine/pet-atlas-meta.js --add nova-build.json`。检查 git diff 只改了 nova 的 key（其他角色的 anchors/special 一字不动）。
2. **花名册（rider-pet-lines.js）**：在对应数组（骑手放 BOTTOM_RIDER_META，英雄/怪兽/特殊放 EXTRA_HERO_META）加入：
   - `id: 'nova'`、`role: 'rider'`（或 ultra/kaiju）、labelZh/labelEn、greetZh/greetEn、hoverZh/hoverEn、dragZh/dragEn。
   - `startShare`：初始横向站位比例（避开其他角色初始位置，如 0.15 / 0.5 / 0.85 之间挑空位）；`speedRange: [48, 64]`。
   - `clickZh / clickEn`：各 6–8 句符合人设的中英文点击台词（点击台词丰富度用户很在意，不要只放 1–2 句）。
3. **引擎专属动作与音效（rider-pet-engine.js）**：如果角色要有自己的专属动作/光线/对打，不要指望默认 fallback（triggerSignature 对未知 id 会落到 gavv 的默认 kinds）：
   - 常量表补齐：PALETTES[id]（粒子配色数组）、SCALES[id]（音符频率数组）、EXTRA_LINES[id]（待机自言自语台词）、SIGNATURE_LINES[id] 或 HERO_SIG_LINES[id]（专属技能气泡文案）。
   - `triggerSignature(i, forceKind)` 分发：把 nova 加进你的分支，调用自定义 `_triggerNovaSignature(p, forceKind)`（bag 随机抽 kinds、首点强制动作、气泡、setState）。
   - `_updatePet` 的 `sigAct` 分支：根据 `p.sd.sigKind` 写每个动作的 pose（用 `sig-0..3` 等槽位）、呼吸/倾斜、特效生成（用 `this._fxPoint(p, 'beamHand')` 等取发射点）与音效 `this._playRiderNote`。特效画在 `_drawSpecialFx` / `projectiles / slashes` 等画布层，**不要依赖精灵图里画好的线**。
   - 如果专属招式涉及角色互动（例如打某个对手）：对手查找用 `this.pets.find(q => q.id === '对手id')` 并做**空值保护**（对手可能已被用户要求删除！）。对撞/对战 director（如 triggerVersus）记得给 nova 留空值或开关保护。
   - 检查按 id/role 写死的判断点（可用 rg 搜 `_role\(|_isGroundBound|_isRiderRole|p\.id ===`）：例如开场调度、连击队列、hover/拖拽台词、配对互动（_socialChecks 里有些只对 rider 生效，确认 nova 该不该参与）。
4. **BottomRiderPets.jsx**：一般不用改（characters 自动来自两个 META 数组）；若要调整桌面显示断点、zIndex 或 getSideWallCeilingY，在这里改。

## 3. 删除一个角色的清单

- roster（rider-pet-lines.js 或对应 META）删条目 → merge_pet_meta.mjs --remove <id> 清 anchors 和 special → 删除 `public/pets/<id>/atlas.webp`（或对应目录）。
- 用 `rg -i "<id>" app public next.config.js` 全仓搜残留（台词文件、引擎 PALETTES/SCALES/台词/分支/定时器/碰撞引用），把死分支清干净。
- 如果该角色被其他角色“寻找对手/对打搭档”引用（例如删哥莫拉会影响迪迦激光找对手），必须给引用方做空值兜底或同步停用对打调度。

## 4. 本地验证方法

### 离线自测
- `python $HOME/.codex/skills/chibi-sprite-pet/scripts\selftest.py`（改 skill 脚本后跑，零网络）。

### 本地测试台（可选）
- 工作区有历史实验台 `<工作区>/analysis/pet-lab/server.py`（默认端口 3025）：它通过 /engine/<file> 映射 PersonalSite 引擎文件、/pets/<id>/<file> 映射图集。**注意**：
  1. 原 server.py 的 /pets 路径里**写死了 id 白名单**，新角色需复制一份 server.py 到自己的临时目录、放宽白名单（或改为校验 id 正则 ^[a-z0-9-]+$ 后防路径穿越）并换独立端口（如 3040），不要直接改别人正在用的脚本。
  2. 原 server.py 硬编码读 `PersonalSite` 工作区的引擎与图集——若你在隔离 worktree 开发，把复制版 server.py 的 ENGINE_DIR / PETS_DIR 指到你的隔离 worktree 路径，才能测到未合并的新代码！

### Playwright 真浏览器验收（必做）
本机 Playwright 推荐写法（Node .cjs 脚本）：
- `require('playwright')`，浏览器 executablePath 用 `C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe`，headless: true。
- 在隔离 worktree 用独立 NEXT_DIST_DIR（如 .next-<任务名>-build）跑 `npx next build` 与 `npx next start -p <空闲端口>`（**绝不用 3001/3002**，3001 是用户的、3002 常是另一会话的 dev server）。服务 Ready 后再跑 Playwright（不要在同一个并行工具块里启动服务和立即测试）。
- 断言项：
  - 桌面 1440×900 与 2160×1259：`.rpe-pet` 数量与 `data-rider-pet` 名单精确匹配预期；无多余 `.rpe-overlay`。
  - 网络层无 /pets/<被删id>/ 请求；图集请求全部 200；document.images 无 naturalWidth===0。
  - 观察 15–20 秒（含自动对战启动窗口）：动作状态切换正常、特效不报错、角色位置不 NaN（transform 无 NaN）。
  - 切到 ?view=timeline 或关于页：宠物 DOM 与 .rpe-overlay 清理为 0；再回首页恢复预期数量。
  - 移动端 390×844 与 375×812：0 宠物、0 横向溢出。
  - 全程 pageerror / console.error = 0。截图留存并用眼睛看一眼。

## 5. 多会话并发下的安全上线流程（极其重要，严格遵守）

用户经常同时开 2–3 个会话改同一个仓库，本地 main 工作区常有未提交改动、本地分支指针落后 origin/main 好几个提交。**绝不在 <PersonalSite 本地仓库路径> 主工作区构建上线、绝不 git add -A、绝不 git reset/checkout/clean 主工作区、绝不强杀别的会话进程。**

标准流程（PowerShell 执行；Node 辅助脚本写成 .mjs/.cjs 文件再跑，不要用 PowerShell 内联双引号复杂 JS，容易被转义搞坏）：

1. `cd <PersonalSite 本地仓库路径>; git fetch origin`，确认远端提交号。用 Node fs 读文件与 `git show origin/main:<path>` 对比时把 CRLF 归一成 LF（Windows CRLF 与旧索引会让 git diff 误报整文件删除）。
2. 创建独立 detached worktree（路径唯一，例如 <临时目录>/release-wt-<唯一后缀>）：`git worktree add --detach <路径> origin/main`。
3. 把 PersonalSite 的 node_modules 以 **junction** 链进去（写 .cjs 或简单 node 脚本）：`fs.symlinkSync(src, dst, 'junction')`。
4. 只把本次任务明确修改/新增的文件复制进 worktree（若是新生成的图集，只复制对应 public/pets/<id>/ 目录文件）。
5. 用**全新独立** NEXT_DIST_DIR 构建：`$env:NEXT_DIST_DIR='.next-<name>-build'; npx next build`（避免旧缓存或正在运行服务占用目录）。确认编译成功且没有新增的 CSS/postcss 解析警告。
6. 本地临时端口（如 3035–3050 里挑空闲且未被占用的）跑 `npx next start -p <port>` 做生产预览验收 → 通过后先 Ctrl+C 停掉本地服务。
7. 显式 git add 本次文件路径（删除的文件用 git rm <path>）→ `git commit --no-verify -m "..."` → git push origin HEAD:main（若期间另一会话又推了新提交导致 non-fast-forward：回到最新 origin/main 新建/变基 worktree 重放这少量显式文件，绝不 force push 覆盖别人！）。
8. 等 Vercel 自动部署（一般 45–90 秒）：
   - **不要用 BUILD_ID 字符串判断上线**：Next 14 App Router 的静态 HTML 里常常不含 BUILD_ID！改为检查 HTML 引用的 JS/CSS 资源内容里是否有本次独有标记（如新方法名、图集 200 或宠物名单变化）。
   - 轮询到上线后在正式域名 https://qin-zhengshuai-portfolio.vercel.app 跑一轮 Playwright 实测（同样断言宠物名单、0 报错等）。
9. 清理临时环境（顺序不能反）：
   - 先确认临时 next start 服务已停（Ctrl+C 并退出会话）。
   - 删 worktree 的 node_modules 前先用 Node `lstatSync(jm).isSymbolicLink()` 断言为 true，再用 `fs.unlinkSync(jm)` **只解除 junction 链接本身**（绝不用递归删除 rmSync recursive，会顺着链接删掉主目录的 node_modules！）。
   - `git worktree remove --force <wt>` 与 `git worktree prune`。
   - 验证 PersonalSite 下的 node_modules 仍然存在。

## 6. 本机工具链踩坑备忘

- PowerShell 会把 node -e "..." 或 python -c "..." 里的双引号/反斜杠/括号解析坏（报 ParserError 或代码变形）：**一律把脚本写成 .cjs/.mjs/.py 文件再执行**。用 Node REPL 写脚本文件时注意：REPL 空闲会自动重置；String.raw 模板里不能出现反引号，也不能出现美元符号紧跟左花括号的插值写法——可在 Python/Node 脚本内部用普通字符串拼接规避。
- 不要把“写脚本文件”和“执行该脚本”放在同一个并行工具调用块里（并行会读到旧文件或不存在的文件）；启动服务器和跑测试也分先后两步。
- PowerShell 的 Get-ChildItem 带 -Include 但 -Path 不带通配符时常返回空；用 Where-Object 或 rg 过滤。
