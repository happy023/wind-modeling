# Windchill 12.1 离线建模工具

从 Git 检出后直接进入本目录。Windows 和 Linux 共用展开的 `runtime/` 目录，便于直接跟踪增删改。工具包包含 Ant 1.10.12 和建模依赖，无需安装工具包、连接服务器或配置数据库。仅用于获授权的内部环境。

## 快速开始

准备完整的 **64 位 JDK 11**，包括 java 和 javac。推荐 Oracle JDK 11.0.19+9-LTS-224。Windows 已验证 Oracle JDK 11.0.12，Linux 已验证 OpenJDK 11.0.25。JDK 需自行安装。

Windows 使用 PowerShell 5.1 或更高版本

```powershell
.\modeling.ps1 .\examples
```

Linux 使用 Bash 4+ 和 bubblewrap（bwrap）。系统须允许创建隔离沙箱。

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

具体持久化模型校验建表 SQL，抽象基类与 @GenAsUnPersistable 模型只校验生成源码、类和元数据。其他父类、接口和关联模型可能需要补充同版本依赖。

## 维护

[采集记录](docs/离线建模包采集与验证记录.md) · [文件清单](docs/runtime-files.csv) · [SHA-256](docs/inventory.txt)

更新 `runtime/` 后执行 `python docs/refresh_inventory.py` 刷新清单和 SHA-256。

Git 中以展开的 `runtime/` 目录跟踪运行时文件。output、output-随机编号及临时工作目录均已忽略。仅在获授权的私有仓库中分发运行依赖。

## 83 模型回归与复采

Windows 使用 jdk-11.0.12，运行时从补齐后的 2,045 个文件（20,583,216 字节）缩至 371 个（8,314,468 字节）。采集后移除了可选的 service.properties。原始 1,833 个文件缺少接口，无法通过编译。从同版服务器按 WC11 路径清单补齐 138 个 class 和 74 个 ClassInfo（含原版 ConfigSpecManaged），按 class 和元数据所在包筛选注册表。JDK 11 探针记录 NIO 打开操作，采集期间关闭 Log4j JMX。另经试删验证，wt/util/resource 下的 RBEntry、RBUUID、RBComment 三个类可省略。
[无探针逐文件对比](docs/regression-83.csv)中 83 份输入、83 份生成源码、166 个 class、83 个 ClassInfo 和 276 份 SQL（含 74 份建表脚本）路径与 SHA-256 全部一致。覆盖范围限于本次模型与 JDK，未复测 Linux。

在工具包根目录执行。只对可信输入使用探针，它记录打开尝试，不提供隔离。使用无空格的新目录。首个参数可换成含 runtime 和 modeling.ps1 的完整基线目录。

```powershell
$jdk = 'C:/jdk/jdk-11.0.12'
$run = Join-Path $env:TEMP ([guid]::NewGuid().ToString('N'))
python docs/probe/collect.py . ../examples $jdk $run
& "$run/candidate/modeling.ps1" ../examples -JDK $jdk
python docs/probe/compare.py "$run/baseline/output" "$run/candidate/output" "$run/report.csv"
```

试删仅在副本进行，最终用不带探针的基线与候选分别在干净目录重跑，再用 compare.py 比对。比较器发现差异返回非零。
