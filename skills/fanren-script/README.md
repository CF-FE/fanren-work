# 凡人单集台本 Skill

独立可移植 Skill（Python 3.10+，仅标准库）。把整个目录交给支持 SKILL.md 的 Agent 即可按 SKILL.md 使用；无需安装本包到生产服务，也不要求依赖另两套 Skill。

- `SKILL.md`：实际创作、审稿、交付与停止条件。
- `scripts/episode_script.py`：`epub-index`、`sources`、`compile`、`verify`、`diff` 五个命令。
- `references/input-output.md`：字段、样例及输入输出说明。
- `references/editorial-review.md`：专业审稿与项目原卡边界。
- `scripts/project_tsv.py`：可选七列候选导出与独立复验。
- `tests/test_episode_script.py`：使用虚构输入的测试。

运行 `python3 scripts/episode_script.py --help` 和 `python3 -m unittest discover -s tests -v`。没有真实生产样本，也未替代现有正式冻结和授权系统。
