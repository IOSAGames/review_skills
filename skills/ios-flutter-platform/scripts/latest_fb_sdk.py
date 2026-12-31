"""Print the latest stable Facebook iOS SDK version for one integration."""
import argparse
from http.client import HTTPException
import json
from urllib.request import Request, urlopen

from inspect_project import fb_version


def latest_fb_sdk():
    request = Request('https://api.github.com/repos/meta/facebook-ios-sdk/releases/latest',
                      headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'ios-flutter-platform'})
    try:
        with urlopen(request, timeout=10) as response:
            release = json.load(response)
        if (not isinstance(release, dict) or release.get('draft') is not False
                or release.get('prerelease') is not False or not isinstance(release.get('tag_name'), str)):
            raise ValueError('返回的发布信息缺少正式版标记或版本号')
        return fb_version(release['tag_name'])
    except (OSError, HTTPException, ValueError, argparse.ArgumentTypeError) as exc:
        raise ValueError(f'无法确定 Facebook iOS SDK 最新稳定版，{exc}') from exc


if __name__ == '__main__':
    try:
        print(latest_fb_sdk())
    except ValueError as exc:
        raise SystemExit(str(exc))
