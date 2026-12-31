#!/data/data/com.tool.tree/files/home/bin/bash
# Thêm ngôn ngữ cho hàng loạt APK bằng ArscTool

# Nạp bản dịch hiện tại
ETC=$PAGE_CONFIG_DIR source language

[ -d "$lang_source_folder" ] || killtree "$langapk_text_1: $lang_source_folder"
[ -d "$lang_apk_folder" ] || killtree "$langapk_text_2: $lang_apk_folder"

count=0
matched=0
failed=0

for source in "$lang_source_folder"/*; do
    [ -d "$source" ] || continue

    apk="$lang_apk_folder/${source##*/}"
    [ -f "$apk" ] || continue

    matched=$((matched + 1))
    lang_dir="$source"
    [ -d "$source/res" ] && lang_dir="$source/res"

    echo "[$matched] ${source##*/}: $langapk_text_3"
    echo
    if arsctool --lang-dir "$lang_dir" -i "$apk"; then
        count=$((count + 1))
        echo
        echo -e "\033[0;32m${source##*/}: $langapk_text_4\033[0m"
    else
        failed=$((failed + 1))
        echo
        echo -e "\033[0;31m${source##*/}: $langapk_text_5\033[0m" >&2
    fi
    echo
    
done

if [ "$matched" -eq 0 ]; then
    killtree "$langapk_text_6"
fi

echo "$langapk_text_7: $count/$matched"
echo
checktime
[ "$failed" -eq 0 ] || exit 1
