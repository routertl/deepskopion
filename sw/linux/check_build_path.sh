# rr unknown-llm (AI-generated)
# SPDX-License-Identifier: LicenseRef-RouteRTL-1.0
# DS-P2.350: sourced by the Buildroot scripts, before they clone anything. Buildroot refuses a PATH
# with whitespace only after the clone and the defconfig. WSL appends the Windows PATH, whose entries
# have spaces.
#   check_build_path GUIDE SECTION    exits 2 with the fix when PATH holds whitespace
check_build_path() {
    case "$PATH" in
        *[[:space:]]*)
            echo "ERROR: PATH contains whitespace (WSL appends Windows entries such as" >&2
            echo "       '/mnt/c/Program Files/...'), and Buildroot refuses to build with it." >&2
            echo "       Remove those entries for this shell, as in $1," >&2
            echo "       section '$2':" >&2
            echo "         export PATH=\"\$(printf '%s' \"\$PATH\" | tr ':' '\\n' | grep -v '[[:space:]]' | paste -sd:)\"" >&2
            exit 2
            ;;
    esac
}
