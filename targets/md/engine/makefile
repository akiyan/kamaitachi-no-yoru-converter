# Mega Drive runtime makefile
#
# SGDK 本体を同梱の vendor/sgdk からネイティブビルドした libmd.a を用いてリンクする。
# GCC 16 は既定が C23 のため、SGDK の `typedef u8 bool;` と衝突する。
# それを避けるため EXTRA_FLAGS に -std=gnu11 を渡している。
#
# 使い方:  ./build.sh         （PATH を整えてからこの makefile を呼ぶ）
#   または  make GDK=vendor/sgdk EXTRA_FLAGS=-std=gnu11

GDK ?= $(CURDIR)/vendor/sgdk
EXTRA_FLAGS ?= -std=gnu11

include $(GDK)/makefile.gen
