"""Repository rule for the macOS opencv-mobile prebuilt distribution.

The macOS archive contains a framework whose static archive is named
``opencv2.framework/Versions/A/opencv2`` without the ``.a`` suffix required by
Bazel's C++ rules. A ``libopencv2.a`` symlink is created in the repository so
the BUILD template can use it as a regular static library source.
"""

def _macos_prebuilt_impl(rctx):
    rctx.download_and_extract(
        url = rctx.attr.url,
        integrity = rctx.attr.integrity,
    )
    target = "opencv2.framework/Versions/A/opencv2"
    if rctx.os.name.startswith("windows"):
        rctx.symlink(target, "libopencv2.a")
    else:
        result = rctx.execute(["/bin/ln", "-s", target, "libopencv2.a"])
        if result.return_code != 0:
            fail("Failed to create libopencv2.a symlink: %s" % result.stderr)
    rctx.template(
        "BUILD.bazel",
        Label("//:prebuilt_macos.BUILD.bazel"),
        substitutions = {},
    )

_macos_prebuilt_attrs = {
    "url": attr.string(mandatory = True),
    "integrity": attr.string(mandatory = True),
}

macos_prebuilt = repository_rule(
    implementation = _macos_prebuilt_impl,
    attrs = _macos_prebuilt_attrs,
)
