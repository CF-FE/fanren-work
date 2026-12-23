# 凡人单集音频 Skill

可独立解压为 fanren-episode-audio 文件夹，入口 SKILL.md；无需安装本包到生产环境才能审阅。

- **scripts/audio.py**：Python 标准库机械核对 PCM16 WAV、局部电平、精确有效时长和语速比例、台本与音频清单，选定已采用片段无损拼接母带、可选本地 FFmpeg MP3、逐轮 SRT 草稿及实测回执。
- **references/**：实际配音流程、声线与审核规范、程序 JSON 接口、来源与权限边界。
- **tests/test_audio.py**：独立合成数据回归。

真实 Qwen-TTS 生成依旧由获准的现行受管入口执行，本包不实现也不替代生产、领用、授权、录音或发布。不覆盖已交付原件，不新增执行次数。使用旧原题和真实批准；不要用本包恢复已明确停止的路线。详细命令见 references/interface.md。
