# Windchill 10.2 和 11 离线建模精简

保留原始工具包。参照 12 版目录和最小配置，分别从各版本选取运行文件，避免混用不同版本的类。每版双平台共用一个展开的 runtime 目录，外置 JDK，运行时直接复制，便于在 Git 中跟踪文件增删改。工具包根目录 `.gitignore` 放行 `runtime/ant/lib`、`manifest` 及 `runtime` 下所有 `build/` 目录，避免被仓库根忽略规则漏掉。文件用途和摘要随包保存。10.2、11 从同版本旧包补充 wt.content 和 wt.inf.container 及其注册表项，使引用 FormatContentHolder、WTContained 的模型可编译并生成 SQL（CAIC 8 个业务模型实测通过）。

针对 XCMG 过程自动配置 51 个模型，按导入类型的继承闭包从同版本完整包（以及 OptionsCore.jar、MPMLink.jar）补充运行所需类与注册表项：wt.access、admin、analytics、aum、build、change2、configuration、eff、effectivity、enterprise、esi、federation、folder、generic、iba、index、lifecycle、locks、maturity、meeting、notify、objecttag、occurrence、option、org、ownership、part、projmgmt、recent、representation、team、translate、type、ufid、workflow，以及 com.ptc.windchill.option.config 与 com.ptc.windchill.mpml 的继承链类。jar 中缺少 ConfigSpecManaged 的 ClassInfo 资源，按同版本 wt.esi.Releasable.ClassInfo.ser 的标记接口结构生成。两版均在 Windows 下用 Corretto 8u462 实测：51 个模型编译通过，43 个持久化模型生成有效建表 SQL，8 个 `@GenAsUnPersistable` 模型不生成建表脚本；`modeling.ps1` / `modeling.sh` 对这类模型跳过 DDL 校验。

线上沿用节点标识和 toolkit_root，以便保留指定节点的派发规则。每个版本使用全新解压目录，两个节点以 jdk1.8 符号链接共享 /opt/wm-jdk8。平台仍由 linux_toolkit.py 创建任务副本并隔离执行。Ant 入口通过当前工作目录定位 ant-launcher.jar，设置相对日志目录。不保留上传包、示例、测试日志或旧运行时。

Windows 同版本 JDK 下，两个版本用 ExampleItem 对比原包副本，各 13 个文件字节一致。旧包三模型样例也通过编译和 SQL 生成。10.2 使用 JDK 8 与 JDK 7 生成的两个文件存在差异，详见包内 README。Linux 统一使用原有 Corretto 8u462，独立脚本、新旧平台执行器及正式路径各 13 个文件一致。两节点含 JDK 从约 1424 MiB 降到 243 MiB。
