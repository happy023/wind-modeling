#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
fail() { echo "$*" >&2; exit 1; }
files=()
jdk=
while (($#)); do
    case "$1" in
        --jdk) jdk=${2:?请指定 JDK 目录}; shift ;;
        *) if [[ -d $1 ]]; then files+=("$1"/*.java); else files+=("$1"); fi ;;
    esac
    shift
done
if [[ -n $jdk ]]; then
    candidates=("$jdk")
else
    candidates=("${JAVA_HOME:-}")
    if command -v javac >/dev/null; then
        candidates+=("$(dirname "$(dirname "$(readlink -f "$(command -v javac)")")")")
    fi
fi
jdk=
for home in "${candidates[@]}"; do
    if [[ -n $home && -x $home/bin/java && -x $home/bin/javac && -f $home/lib/tools.jar ]] &&
       "$home/bin/java" -version 2>&1 | grep 'version "1[.]7[.]' >/dev/null; then
        jdk=$(realpath "$home")
        break
    fi
done
[[ -n $jdk ]] || fail "请安装完整的 64 位 JDK 7，设置 JAVA_HOME 或使用 --jdk 指定目录。"
for tool in bwrap; do command -v "$tool" >/dev/null || fail "缺少 $tool，请安装 bubblewrap。"; done
work=$(mktemp -d "$root/work-XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
wt=$work/windchill
[[ -d $root/runtime ]] || fail "缺少运行时目录：$root/runtime"
mkdir -p "$wt"
cp -a "$root/runtime/." "$wt/"
printf '127.0.0.1 localhost\n' > "$work/hosts"
mkdir -p "$wt"/{logs,src_gen,db/sql3,lib,codebase/WEB-INF/lib,buildlogs}
declare -A packages=()
models=()
for file in "${files[@]}"; do
    name=${file##*/}
    [[ $name != _* ]] || continue
    [[ -f $file && $name =~ ^[a-zA-Z][a-zA-Z0-9_]*\.java$ ]] || fail "无效文件 $file"
    pkg=$(sed -nE 's/^[[:space:]]*package[[:space:]]+([a-zA-Z0-9_.]+)[[:space:]]*;.*/\1/p' "$file")
    [[ $pkg =~ ^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)*$ ]] || fail "无效包名 $file"
    rel=${pkg//.//}
    packages[$pkg]=1
    models+=("$rel/${name%.java}")
    mkdir -p "$wt"/{src,src_gen,db/sql3,codebase}/"$rel"
    [[ ! -e $wt/src/$rel/$name ]] || fail "重复模型 $file"
    cp -- "$file" "$wt/src/$rel/"
done
((${#models[@]})) || fail "用法：bash modeling.sh examples [--jdk 目录]"
# Debian/Ubuntu 的 JDK 将配置链接到 /etc，沙箱只读挂载对应版本。
jdk_config=()
config=/etc/java-7-openjdk
if [[ -d $config && $jdk == /usr/lib/jvm/java-7-openjdk-* ]]; then
    jdk_config+=(--ro-bind "$config" "$config")
fi
ant() {
    env -i JAVA_TOOL_OPTIONS="-Xmx${WM_HEAP_MIB:-1024}m" HOME=/tmp LANG=C.UTF-8 JAVA_HOME=/jdk WT_HOME=/wt wt_home=/wt PATH=/jdk/bin:/usr/bin:/bin \
        "$(command -v bwrap)" --unshare-all --die-with-parent --cap-drop ALL --hostname localhost \
        --ro-bind "$work/hosts" /etc/hosts --ro-bind /usr /usr --symlink usr/bin /bin \
        --symlink usr/lib64 /lib64 --symlink usr/lib /lib --proc /proc --dev /dev --tmpfs /tmp \
        "${jdk_config[@]}" --ro-bind "$jdk" /jdk --bind "$wt" /wt --chdir /wt \
        /jdk/bin/java -Dant.home=/wt/ant -cp /wt/ant/lib/ant-launcher.jar \
        org.apache.tools.ant.launch.Launcher -nouserlib -f bin/tools.xml "$@"
}
ant class '-Dclass.includes=**/*.java' -Dclass.encoding=UTF-8 -Dclass.source_ver=1.7 -Dclass.target_ver=1.7
for pkg in "${!packages[@]}"; do ant sql_script "-Dgen.input=$pkg.*" -Dlog.dir=logs; done
out=$work/output
cd "$wt"
for model in "${models[@]}"; do
    rel=${model%/*}
    cls=${model##*/}
    ddl="db/sql3/$rel/create_${cls}_Table.sql"
    # 非持久化模型和抽象基类不要求独立建表，跳过 DDL 校验
    if ! grep -Eq "@GenAsUnPersistable([^A-Za-z0-9_]|$)|^[[:space:]]*(public[[:space:]]+)?abstract[[:space:]]+class[[:space:]]+$cls([^A-Za-z0-9_]|$)" "src/$model.java"; then
        [[ $(realpath -e -- "$ddl") == "$wt/$ddl" && -f $ddl ]] || fail "无效路径 $ddl"
        grep -Eiq 'CREATE[[:space:]]+TABLE' "$ddl" || fail "无效建表文件 $ddl"
    fi
    # Collect package SQL only once, even when many models share it.
    sql=()
    if [[ -n ${packages[${rel//\//.}]:-} ]]; then
        sql=("db/sql3/$rel/"*.sql)
        packages[${rel//\//.}]=""
    fi
    for path in "src/$model.java" "src_gen/$rel/_$cls.java" "codebase/$model.class" \
        "codebase/$rel/_$cls.class" "codebase/$model.ClassInfo.ser" \
        "codebase/$model"\$*.class "codebase/$rel/_$cls"\$*.class "${sql[@]}"; do
        [[ -f $path && -s $path && $(realpath -e -- "$path") == "$wt/$path" ]] || fail "缺失或无效产物 $path"
        if [[ $path == *.class ]]; then
            header=$(od -An -tx1 -N8 -- "$path" | tr -d '[:space:]')
            [[ $header == cafebabe00000033 ]] || fail "Expected Java 7 class (51.0): $path"
        fi
        mkdir -p "$out/${path%/*}"
        cp -- "$path" "$out/$path"
    done
done
dest=$root/output
[[ ! -e $dest ]] || dest=$root/output-${work##*-}
mv -T -- "$out" "$dest"
echo "OK -> $dest"
