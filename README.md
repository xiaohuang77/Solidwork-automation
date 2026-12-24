# SolidWorks Automation · 可编辑零件建模

这个版本将 SolidWorks Skill、Python COM 建模脚本和本地 MCP 服务放在一起。可用它检查导入零件的特征树，在副本中构建双截面放样、按孔轴做圆周阵列，并让孔位和齿盘随杆身轴距联动。

## 从同面齿连杆开始

按 [建模示例](references/native-editable-parts.md) 检查原件、生成母齿、选择孔轴并建立尺寸方程。示例包含可直接传给 MCP 的 JSON 参数和保存重开后的几何复核方法。

| 操作 | MCP 工具 | 应核对的结果 |
| --- | --- | --- |
| 识别可编辑特征 | `solidworks_inspect_editability` | 基体来源、驱动尺寸、草图和现有方程 |
| 生成原生放样 | `solidworks_native_loft` | 两个对应的凸截面、Blend 特征和实体数 |
| 绕孔轴复制母齿 | `solidworks_pattern` 的 `cylinder_axis` | 圆柱面唯一、轴向正确、实例数与相位符合设计 |
| 联动线性尺寸 | `solidworks_link_dimensions` | 单配置中目标尺寸与方程一致 |
| 试改并检查 | `solidworks_update_dimension` | 检查 `value_verified`、重建状态、保存结果和重开后的孔轴 |

新增建模能力处于试用阶段。SolidWorks 2021 SP5.1 中文版的同面齿连杆案例覆盖了放样、阵列、保存重开和轴距联动。实际零件需在副本上复核几何与装配配合。

## 本地运行

在 Windows 上安装 Python 3.10 或更新版本，使用原生建模功能前先启动一次已授权的 SolidWorks。以下命令在当前分支根目录运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r mcp-server\requirements.txt
.\.venv\Scripts\python.exe scripts\validate_mcp.py
```

用 [SKILL.md](SKILL.md) 作为技能入口。将 MCP 客户端的启动命令指向上面环境的 Python 绝对路径，参数指向本仓库的 `mcp-server/server.py` 绝对路径。默认使用 stdio，客户端通过 `sw_search_tools`、`sw_describe_tool` 和 `sw_call_tool` 检索并调用工具。配置及注册方法见 [MCP 使用说明](mcp-server/README.md)。

## 离线回归与打包

```powershell
.\.venv\Scripts\python.exe -m pip install pytest pytest-asyncio PyYAML
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe scripts\build_skill_release.py
.\.venv\Scripts\python.exe scripts\build_mcpb.py
```

离线回归使用测试替身检查参数、尺寸单位、选择规则、错误处理和 MCP 工具注册。真机复核应另行记录 SolidWorks 版本、零件来源、主尺寸修改前后的测量值和装配干涉结果。

## 来源与许可

基于 [SolidWorks Automation Skill 的 0770497 版本](https://github.com/wzyn20051216/solidworks-automation-skill/tree/07704974cbff9ce2714df031b9f19054a069ebea) 提取技能运行时、MCP 服务及相关测试，保留 [MIT 许可证](LICENSE) 和上游作者署名。此仓库包含可编辑零件建模扩展及独立打包支持。
