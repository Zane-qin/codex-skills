# chibi-sprite-pet

2D Q 版精灵图表（Sprite Atlas）电子宠物生成与引擎接入 Skill：从参考图生底图与 8 套 2×2 动作包，经抠图、归一化、锚点与特效挂点计算，打包成 4×8（32 姿势）WebP 图集并接入网页桌宠引擎（含 `rider-pet-engine` 工作流与多会话安全上线流程）。

## 安装

把整个 `chibi-sprite-pet` 文件夹放到 Codex 用户级 skills 目录：

- 用户级目录：`~/.codex/skills/chibi-sprite-pet/`（即 `SKILL.md` 位于 `~/.codex/skills/chibi-sprite-pet/SKILL.md`）
- 然后新开 Codex 会话即可用 `$chibi-sprite-pet` 调用。

## 依赖与密钥配置

- Python 3.10+；生图与打包用到 Pillow、numpy，合并元数据脚本用到 Node.js 18+。
- 安装 Python 依赖：`pip install -r requirements.txt`（离线自测不需要联网）。
- 火山引擎 Ark API Key：**只通过环境变量或外部 env 文件提供**，本仓库不含任何密钥：
  - 推荐设置环境变量 `ARK_API_KEY`（可选 `ARK_ENV_FILE` 指向本地 .env 路径）；
  - 或在调用 `generate_sheets.py` 时传 `--env-file <你的.env文件路径>`（文件内一行 `ARK_API_KEY=...`）。

## 离线自测

安装依赖后，无需任何密钥即可运行：

`F3`bash
python scripts/selftest.py
`F3`

如想额外拿某份真实 `pet-atlas-meta.js` 副本测合并/替换，可设置环境变量 `PET_META_SAMPLE=<path/to/pet-atlas-meta.js>` 后再跑。

## 快速调用

- 新捏一个角色：`用 $chibi-sprite-pet 帮我根据这张参考图捏一个新的 Q 版网页电子宠物`
- 给现有桌宠加角色：`用 $chibi-sprite-pet 给 PersonalSite 桌宠引擎加一个新角色，参考图我发你`
- 替换坏掉的一帧：`用 $chibi-sprite-pet 的 patch_pose 把 sig-1 这一格换掉，其他帧别动`

## 文件说明

- `SKILL.md` + `agents/openai.yaml`：Skill 入口与调用元数据
- `references/`：生成流程与排障、图集锚点规范、引擎集成与多会话安全上线手册（引擎手册含 PersonalSite 专属说明，`scripts/` 本身通用）
- `scripts/`：提示词构建、Ark 客户端、动作表生成与 QA、图集构建、单格替换、元数据合并、离线自测
