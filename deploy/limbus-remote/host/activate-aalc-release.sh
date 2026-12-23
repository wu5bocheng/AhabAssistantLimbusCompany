#!/bin/bash
set -u
expected=2da1251f328d4be57bb9b2a3daf9b948ebaf53cd
release=bdf5327cceb414e70af726587920d567f01239eb
p=/opt/aalc-lab/source
g() { git -C "$p" "$@"; }
head=$(g rev-parse HEAD) || exit 0
if [ "$head" = "$release" ]; then exit 0; fi
if [ "$head" != "$expected" ] || [ "$(g branch --show-current)" != linux ] ||
   [ -n "$(g status --porcelain)" ] || [ -n "$(ss -lntH 'sport = :62333')" ]; then
   echo 'AALC recovery release activation skipped: checkout changed or another AALC is running.'
   exit 0
fi
if g merge-base --is-ancestor "$expected" "$release" && g merge --ff-only "$release"; then
   echo "Activated tested AALC recovery release $release"
else
   echo 'AALC recovery release activation skipped: fast-forward failed.'
fi
exit 0
