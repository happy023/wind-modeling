# Windchill 10.2 离线建模

Windows 与 Linux 共用本目录展开的 `runtime/` 目录，内含本版本的 Windchill 依赖及 Ant，便于直接跟踪增删改。无需安装工具包。请使用有授权的环境，勿公开分发厂商组件。

准备完整的 64 位 JDK 7（含 lib/tools.jar），设置 JAVA_HOME 或将 javac 加入 PATH。Linux 还需 Bash 4+、bubblewrap 和可用的用户命名空间。

在本目录运行以下任一命令。可将 examples 换为 UTF-8 持久化模型目录，Windows 可追加 `-JDK 目录`，Linux 可追加 `--jdk 目录`。

```powershell
.\modeling.ps1 .\examples
```

```bash
bash modeling.sh examples
```

成功时生成 output 目录，已有输出时自动使用唯一后缀。示例生成 13 个文件，包括源码、生成类、ClassInfo 和 Oracle SQL。脚本要求具体持久化模型生成建表脚本。抽象基类和`@GenAsUnPersistable` 模型不生成建表脚本，只校验源码、生成类与 ClassInfo。只处理可信源码。

## 精简依据

从同版本旧包选取 Ant、tools.xml、ohioImport.xml、注解处理和 SQL 工具 JAR，以及 wt.fc、util、pds、method、pom、identity、introspection、vc、content、inf.container 等基础包；按业务模型继承闭包补充 wt.access、admin、analytics、aum、build、change2、configuration、eff、effectivity、enterprise、esi、federation、folder、generic、iba、index、lifecycle、locks、maturity、meeting、notify、objecttag、occurrence、option、org、ownership、part、projmgmt、recent、representation、team、translate、type、ufid、workflow，以及 com.ptc.windchill.option.config（取自 OptionsCore.jar）和 com.ptc.windchill.mpml 所需继承链类（取自 MPMLink.jar），注册表项同步取自同版本完整包。ConfigSpecManaged 在 jar 中无 ClassInfo 资源，按同版本 wt.esi.Releasable.ClassInfo.ser 的标记接口结构生成。沿用 12 版最小离线 wt.properties。未打包 JDK、项目代码、业务数据及完整服务器类库。用到其他 Windchill 模块的模型可能需补充同版本依赖。

清单见 [runtime-files.csv](docs/runtime-files.csv)。更新 `runtime/` 后执行 `python docs/refresh_inventory.py` 刷新清单和 SHA-256。日常运行无需 Python。

只接受 JDK 7。Ant 明确指定 source 和 target 为 1.7，发布输出前逐个检查所有交付 class（含内部类）的魔数及版本 51.0。Windows 使用 7u72，Linux 使用 Azul Zulu 7u352。不同操作系统或补丁版本的文件不要求字节一致。

## 83 模型回归与复采

Windows 使用 JDK 7u72，运行时从 6,586 个文件（33,461,326 字节）缩至 376 个（6,118,541 字节）。实际读取的 377 个候选文件中移除了可选的 service.properties。相对原 JDK 8 精简包补回 wt.content 下的 _ContentItem、_HttpContentOperation 以及 wt.fc 下的 Item、_Item 四个类。
[无探针逐文件对比](docs/regression-83.csv)中 83 份输入、83 份生成源码、166 个 class、83 个 ClassInfo 和 276 份 SQL（含 74 份建表脚本）路径与 SHA-256 全部一致。[Linux 独立回归](docs/regression-83-linux.csv)使用 Zulu 7u352，同样 691 个文件全部一致。两个平台均检查了 166 个 class 的版本。覆盖范围限于本次模型与 JDK。

在工具包根目录执行。只对可信输入使用探针，它记录打开尝试，不提供隔离。使用无空格的新目录。复采时将 $full 指向包含完整 runtime 和当前 modeling.ps1 的基线副本，$models 指向直接包含 83 份手写源码的目录。

```powershell
$jdk = 'D:/vm/jdk1.7'
$run = Join-Path $env:TEMP ([guid]::NewGuid().ToString('N'))
python docs/probe/collect.py $full $models $jdk $run
& "$run/candidate/modeling.ps1" $models -JDK $jdk
python docs/probe/compare.py "$run/baseline/output" "$run/candidate/output" "$run/report.csv"
```

试删仅在副本进行，最终用不带探针的基线与候选分别在干净目录重跑，再用 compare.py 比对。比较器发现差异返回非零。
