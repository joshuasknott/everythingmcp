#!/bin/sh
set -eu
cd "$(dirname "$0")"
: "${EMCP_MAC_SIGN_IDENTITY:?Set a Developer ID Application identity}"
: "${EMCP_NOTARY_PROFILE:?Set a Keychain notarytool profile name}"
python setup.py bdist_dmg
set -- build/*.dmg
test "$#" -eq 1 && test -f "$1" || exit 1
codesign --verify --strict --deep build/EverythingMCP.app
codesign --force --timestamp --sign "$EMCP_MAC_SIGN_IDENTITY" "$1"
xcrun notarytool submit "$1" --keychain-profile "$EMCP_NOTARY_PROFILE" --wait
xcrun stapler staple "$1"
xcrun stapler validate "$1"
spctl --assess --type open --context context:primary-signature "$1"
