# Windchill 11 离线建模

Windows 与 Linux 共用本目录展开的 `runtime/` 目录，内含本版本的 Windchill 依赖及 Ant，便于直接跟踪增删改。无需安装工具包。请使用有授权的环境，勿公开分发厂商组件。

准备完整的 64 位 JDK 8（含 lib/tools.jar），设置 JAVA_HOME 或将 javac 加入 PATH。Linux 还需 Bash 4+、bubblewrap 和可用的用户命名空间。

在本目录运行以下任一命令。可将 examples 换为 UTF-8 持久化模型目录，Windows 可追加 `-JDK 目录`，Linux 可追加 `--jdk 目录`。

```powershell
.\modeling.ps1 .\examples
```

```bash
bash modeling.sh examples
```

成功时生成 output 目录，已有输出时自动使用唯一后缀。示例生成 13 个文件，包括源码、生成类、ClassInfo 和 Oracle SQL。脚本要求持久化模型生成建表脚本；`@GenAsUnPersistable` 模型不生成建表脚本，只校验源码、生成类与 ClassInfo。只处理可信源码。

## WC11 依赖与回归

当前运行时基于 [83 个回归模型](../examples/README.md) 采集。Windows Corretto 8u462 实测，运行时从 7,775 个文件（38,105,393 字节）缩至 372 个（6,131,457 字节）。[逐文件对比](docs/regression-83.csv)覆盖 83 份输入、83 份生成源码、166 个 class、83 个 ClassInfo、276 份 SQL，路径和 SHA-256 全部相同。此次未验证 Linux。

[依赖明细](docs/runtime-files.csv)包含 262 个 class、93 个 ClassInfo、11 个 JAR、3 个 properties、2 个构建 XML 和 ant.bat。更新后执行 `python docs/refresh_inventory.py` 刷新清单和 SHA-256。

这是测试集覆盖的可用集合。其他模块可能需要从同版本安装补齐。ConfigSpecManaged.ClassInfo.ser 仍为原工具包按 Releasable 模板生成的文件，尚未与厂商原件核对。详见[调查记录](../../docs/superpowers/specs/2026-12-31-modeling-dependencies-design.md)。

## 重新采集（Windows，JDK 8）

仅对可信模型在独立目录运行。探针利用 Java 8 文件访问检查记录打开尝试，仅用于诊断，不提供安全隔离。目标目录必须不存在且路径不含空格。第一个参数可替换为包含原始 runtime 和 modeling.ps1 的备份目录。采集器只筛选输入运行时已有的文件。

```powershell
$jdk = 'C:/jdk/corretto-1.8.0_462'
$run = Join-Path $env:TEMP ("wc11-" + [guid]::NewGuid().ToString('N'))
python docs/probe/collect.py . ../examples $jdk $run
& "$run/candidate/modeling.ps1" ../examples -JDK $jdk
python docs/probe/compare.py "$run/baseline/output" "$run/candidate/output" "$run/diff.csv"
```

如有差异，比较器返回非零值。采集输出是候选集，可能包含可选文件。只在副本中试删，并重新运行无探针的基准与候选版本。保留模型、JDK 和编码一致，避免旧输出混入。
