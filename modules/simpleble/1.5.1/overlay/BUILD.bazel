load("@rules_objc//:objc.bzl", "objc_library")

package(default_visibility = ["//visibility:public"])

config_setting(
    name = "linux",
    constraint_values = ["@platforms//os:linux"],
)

config_setting(
    name = "macos",
    constraint_values = ["@platforms//os:macos"],
)

config_setting(
    name = "windows",
    constraint_values = ["@platforms//os:windows"],
)

_COMMON_SRCS = glob([
    "simpleble/src/frontends/base/*.cpp",
    "simpleble/src/frontends/safe/*.cpp",
    "simpleble/src/backends/common/*.cpp",
    "simpleble/src/backends/simulator/*.cpp",
    "simpleble/src/backends/simulator/core/*.cpp",
    "simpleble/src/backends/dongl/*.cpp",
    "simpleble/src/backends/dongl/serial/*.cpp",
    "simpleble/src/Config.cpp",
    "simpleble/src/Error.cpp",
    "simpleble/src/Exceptions.cpp",
    "simpleble/src/Logging.cpp",
    "simpleble/src/Utils.cpp",
])

cc_library(
    name = "simpleble_c_sources",
    srcs = glob([
        "simpleble/src/backends/dongl/protocol/*.pb.c",
        "dependencies/internal/src/nanopb/*.c",
    ]),
    hdrs = glob([
        "simpleble/src/backends/dongl/protocol/*.pb.h",
        "dependencies/internal/include/nanopb/*.h",
    ]),
    includes = [
        "dependencies/internal/include",
        "simpleble/src/backends/dongl",
    ],
    visibility = ["//visibility:private"],
)

_INCLUDES = [
    "simpleble/include",
    "simpleble/src",
    "simpleble/src/builders",
    "simpleble/src/external",
    "simpleble/src/backends/common",
    "simpleble/src/backends/dongl",
    "simpleble/src/backends/simulator",
    "simpleble/src/frontends/safe",
    "dependencies/external",
    "dependencies/internal/include",
]

cc_library(
    name = "simpleble_core",
    srcs = _COMMON_SRCS + select({
        ":linux": glob([
            "simpleble/src/backends/linux/*.cpp",
            "simplebluez/src/*.cpp",
            "simplebluez/src/interfaces/*.cpp",
            "simplebluez/src/standard/*.cpp",
            "simpledbus/src/*.cpp",
            "simpledbus/src/advanced/*.cpp",
            "simpledbus/src/base/*.cpp",
            "simpledbus/src/interfaces/*.cpp",
            "simpleble/src/backends/dongl/usb/UsbHelperLinux.cpp",
        ]),
        ":windows": glob([
            "simpleble/src/backends/windows/*.cpp",
            "simpleble/src/backends/dongl/usb/UsbHelperWindows.cpp",
        ]),
        ":macos": glob([
            "simpleble/src/backends/dongl/usb/UsbHelperApple.cpp",
        ]),
        "//conditions:default": [],
    }),
    hdrs = glob([
        "simpleble/include/**/*.h",
        "simpleble/src/**/*.h",
        "simpleble/src/**/*.hpp",
        "simplebluez/include/**/*.h",
        "simplebluez/include/**/*.hpp",
        "simplebluez/src/**/*.h",
        "simplebluez/src/**/*.hpp",
        "simpledbus/include/**/*.h",
        "simpledbus/include/**/*.hpp",
        "simpledbus/src/**/*.h",
        "simpledbus/src/**/*.hpp",
        "dependencies/external/**/*.h",
        "dependencies/external/**/*.hpp",
        "dependencies/internal/include/**/*.h",
        "dependencies/internal/include/**/*.hpp",
    ], allow_empty = True),
    includes = _INCLUDES + select({
        ":linux": [
            "simplebluez/include",
            "simpledbus/include",
        ],
        "//conditions:default": [],
    }),
    defines = [
        "SIMPLEBLE_BACKEND_DONGL=1",
        "SIMPLEBLE_BACKEND_PLAIN=0",
        "SIMPLEBLE_BACKEND_IOS=0",
        "SIMPLEBLE_BACKEND_ANDROID=0",
        "SIMPLEBLE_LOG_LEVEL=SIMPLEBLE_LOG_LEVEL_INFO",
        "SIMPLEBLE_VERSION=\\\"1.5.1\\\"",
        "FMT_HEADER_ONLY",
    ] + select({
        ":linux": [
            "SIMPLEBLE_BACKEND_LINUX=1",
            "SIMPLEBLE_BACKEND_WINDOWS=0",
            "SIMPLEBLE_BACKEND_MACOS=0",
            "SIMPLEDBUS_LOG_LEVEL=FATAL",
            "SIMPLEBLUEZ_LOG_LEVEL=FATAL",
        ],
        ":windows": [
            "SIMPLEBLE_BACKEND_LINUX=0",
            "SIMPLEBLE_BACKEND_WINDOWS=1",
            "SIMPLEBLE_BACKEND_MACOS=0",
        ],
        ":macos": [
            "SIMPLEBLE_BACKEND_LINUX=0",
            "SIMPLEBLE_BACKEND_WINDOWS=0",
            "SIMPLEBLE_BACKEND_MACOS=1",
        ],
        "//conditions:default": [],
    }),
    copts = select({
        ":windows": ["/std:c++20", "/utf-8", "/D_WIN32_WINNT=0x0A00", "/D_USE_MATH_DEFINES"],
        "//conditions:default": ["-std=c++17"],
    }),
    linkopts = select({
        ":windows": ["setupapi.lib", "windowsapp.lib", "runtimeobject.lib"],
        "//conditions:default": [],
    }),
    deps = select({
        ":linux": ["@dbus//:dbus"],
        "//conditions:default": [],
    }) + [":simpleble_c_sources"],
)

objc_library(
    name = "simpleble_macos",
    srcs = glob(["simpleble/src/backends/macos/*.mm"]),
    hdrs = glob(["simpleble/src/backends/macos/*.h"]),
    includes = _INCLUDES + ["simpleble/src/backends/macos"],
    copts = ["-fobjc-arc", "-std=c++17"],
    linkopts = [
        "-framework Foundation",
        "-framework CoreBluetooth",
        "-framework IOBluetooth",
        "-framework IOKit",
    ],
    deps = [":simpleble_core"],
    visibility = ["//visibility:private"],
)

cc_library(
    name = "simpleble",
    hdrs = glob([
        "simpleble/include/**/*.h",
        "simpleble/src/**/*.h",
        "simpleble/src/**/*.hpp",
        "dependencies/external/**/*.h",
        "dependencies/external/**/*.hpp",
        "dependencies/internal/include/**/*.h",
        "dependencies/internal/include/**/*.hpp",
    ], allow_empty = True),
    includes = ["simpleble/include", "dependencies/external", "dependencies/internal/include"],
    deps = [":simpleble_core"] + select({
        ":macos": [":simpleble_macos"],
        "//conditions:default": [],
    }),
    visibility = ["//visibility:public"],
)
