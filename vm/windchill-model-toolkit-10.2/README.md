# Windchill 10.2 离线建模

Windows 与 Linux 共用本目录的 `runtime.zip`，内含本版本的 Windchill 依赖及 Ant。无需安装工具包。请使用有授权的环境，勿公开分发厂商组件。

准备完整的 64 位 JDK 7 或 8（含 lib/tools.jar），设置 JAVA_HOME 或将 javac 加入 PATH。Linux 还需 Bash 4+、unzip、bubblewrap 和可用的用户命名空间。

在本目录运行以下任一命令。可将 examples 换为 UTF-8 持久化模型目录，Windows 可追加 `-JDK 目录`，Linux 可追加 `--jdk 目录`。

```powershell
.\modeling.ps1 .\examples
```

```bash
bash modeling.sh examples
```

成功时生成 output 目录，已有输出时自动使用唯一后缀。示例生成 13 个文件，包括源码、生成类、ClassInfo 和 Oracle SQL。脚本要求每个模型生成建表脚本。只处理可信源码。

## 精简依据

从同版本旧包选取 Ant、tools.xml、ohioImport.xml、注解处理和 SQL 工具 JAR，以及 wt.fc、util、pds、method、pom、identity、introspection 和版本引用类。沿用 12 版最小离线 wt.properties，注册表仅取 wt.fc。未打包 JDK、项目代码、业务数据及完整服务器类库。用到其他 Windchill 模块的模型可能需补充同版本依赖。

清单见 [runtime-files.csv](docs/runtime-files.csv)。更新归档后执行 `python docs/refresh_inventory.py` 刷新清单和 SHA-256。日常运行无需 Python。

Windows 以 JDK 7u72 对比旧包，示例全部文件逐字节一致。Linux 使用 Corretto 8u462。10.2 使用 JDK 8 编译会提示 source 1.7 的引导类路径警告。与 JDK 7 相比，示例的 _ExampleItem.class 和 ExampleItem.ClassInfo.ser 有差异。复现旧包请使用 JDK 7u72。
