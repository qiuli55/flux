#!/usr/bin/env bash
# 发布 Flux Android：推送版本标签，由 GitHub Actions 签名和上传 APK。
# 用法：deploy/release-mobile.sh "更新说明"
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
build_file=apps/mobile-controller/app/build.gradle.kts
version_name="$(sed -nE 's/^[[:space:]]*versionName = "([^"]+)".*/\1/p' "$build_file")"
version_code="$(sed -nE 's/^[[:space:]]*versionCode = ([0-9]+).*/\1/p' "$build_file")"
if [[ ! "$version_name" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! "$version_code" =~ ^[1-9][0-9]*$ ]]; then
  echo "无法读取 Android 版本号" >&2
  exit 1
fi

if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "请先提交发版改动，确保标签指向正确的源代码" >&2
  exit 1
fi

tag="v$version_name"
head="$(git rev-parse HEAD)"
if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
  if [[ "$(git rev-list -n1 "$tag")" != "$head" ]]; then
    echo "$tag 已指向另一提交，请提高版本号" >&2
    exit 1
  fi
else
  git tag -a "$tag" -m "${1:-Flux 移动端 $version_name（versionCode $version_code）}"
fi

# 不强推标签，GitHub 上已有同名不同提交时由 Git 拒绝，避免替换已发布版本。
git push origin "refs/tags/$tag"
printf 'GitHub Actions 将在签名校验通过后上传 flux-mobile-%s-vc%s.apk\n' "$version_name" "$version_code"
