# 凡人单集封面 Skill + 本地程序

将本目录按使用方支持的技能发现方式放入技能目录，或直接载入 SKILL.md。交付为独立文件包，不做仓库、技能安装或生产配置修改。核心手册见 SKILL.md；可调用参数与输入例见 references/program.md；固定坐标见 references/layout.md，历史案例见 references/creative-guide.md。

程序依赖 Python 3.10+、Pillow 和 fonttools；仅本地合成题字或处理已经取得许可的候选，不生成剧情画、不改变审批、不宣称通过视觉验收。运行测试：`python -B -m unittest discover -s tests -v`（测试仅使用临时合成图和本地已有字体，不调用生成服务）。
