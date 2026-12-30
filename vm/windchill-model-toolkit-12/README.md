# Windchill 12.1 离线建模工具

从 Git 检出后直接进入本目录。Windows 和 Linux 共用同一个 runtime.zip，无需手动解压或重新打包。工具包包含 Ant 1.10.12 和建模依赖，无需安装工具包、连接服务器或配置数据库。仅用于获授权的内部环境。

## 快速开始

准备完整的 **64 位 JDK 11**，包括 java 和 javac。推荐 Oracle JDK 11.0.19+9-LTS-224。Windows 已验证 Oracle JDK 11.0.12，Linux 已验证 OpenJDK 11.0.25。JDK 需自行安装。

Windows 使用 PowerShell 5.1 或更高版本

```powershell
.\modeling.ps1 .\examples
```

Linux 使用 Bash 4+、unzip 和 bubblewrap（bwrap）。系统须允许创建隔离沙箱。

```bash
bash modeling.sh examples
```

首次运行请使用随包样例 org.example.model.ExampleItem。将 examples 换成自己的 UTF-8 Java 文件或目录即可。目录只取当前层的手写模型，跳过下划线开头的生成文件。建议使用可写的短路径。仅处理可信源码。

## JDK 版本

默认依次检查 JAVA_HOME 和 PATH 中的 javac。缺少 JDK 时，安装 JDK 11 后将 JAVA_HOME 指向包含 bin 的目录，重新打开终端。也可单次指定 JDK 根目录，显式参数优先。

- Windows 在命令末尾添加 `-JDK "<JDK 根目录>"`。
- Linux 在命令末尾添加 `--jdk "<JDK 根目录>"`。

## 结果

以最后的 OK 输出为准。首次写入 output，已有结果时使用 output-随机编号。工作目录自动清理。src 保存输入副本，src_gen 保存生成基类，codebase 包含 class 和 ClassInfo.ser，db/sql3 包含 Oracle SQL。只生成文件，不执行 SQL。

适用于继承 wt.fc.WTObject 并生成独立表的模型。其他父类、接口和关联模型可能需要补充同版本依赖。

## 维护

[采集记录](docs/离线建模包采集与验证记录.md) · [文件清单](docs/runtime-files.csv) · [SHA-256](docs/inventory.txt)

Git 中只保留一份 runtime.zip。output、output-随机编号及临时工作目录均已忽略。仅在获授权的私有仓库中分发运行依赖。
