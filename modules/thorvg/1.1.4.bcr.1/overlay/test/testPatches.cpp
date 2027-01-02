#include "catch.hpp"
#include "tools/cpp/runfiles/runfiles.h"
#include <thorvg.h>
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <memory>
#include <string>
#include <vector>

using namespace tvg;

namespace
{
struct Engine
{
    Engine() { REQUIRE(Initializer::init() == Result::Success); }
    ~Engine() { Initializer::term(); }
};

std::vector<char> fontData(const char* variable)
{
    auto path = std::getenv(variable);
    REQUIRE(path);
    std::string error;
    std::unique_ptr<bazel::tools::cpp::runfiles::Runfiles> runfiles(
        bazel::tools::cpp::runfiles::Runfiles::CreateForTest(BAZEL_CURRENT_REPOSITORY, &error));
    INFO("runfiles: " << error);
    REQUIRE(runfiles);
    auto resolved = runfiles->Rlocation(path);
    INFO("font resource: " << path << ", resolved path: " << resolved);
    REQUIRE_FALSE(resolved.empty());
    std::ifstream file(resolved, std::ios::binary);
    REQUIRE(file.is_open());
    return {std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
}

uint32_t read32(const char* data)
{
    auto p = reinterpret_cast<const unsigned char*>(data);
    return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

void write32(char* data, uint32_t value)
{
    for (int i = 3; i >= 0; --i, value >>= 8) data[i] = static_cast<char>(value);
}

std::vector<char> collection(const std::vector<char>& font)
{
    // Collection table offsets are relative to the whole file, including its header.
    std::vector<char> data(16 + font.size());
    std::memcpy(data.data(), "ttcf", 4);
    write32(data.data() + 4, 0x00010000);
    write32(data.data() + 8, 1);
    write32(data.data() + 12, 16);
    std::copy(font.begin(), font.end(), data.begin() + 16);
    auto count = (static_cast<unsigned char>(font[4]) << 8) | static_cast<unsigned char>(font[5]);
    for (int i = 0; i < count; ++i) {
        auto offset = data.data() + 16 + 12 + i * 16 + 8;
        write32(offset, read32(offset) + 16);
    }
    return data;
}

std::vector<uint32_t> render(Paint* paint)
{
    std::vector<uint32_t> pixels(256 * 256);
    std::unique_ptr<SwCanvas> canvas(SwCanvas::gen());
    REQUIRE(canvas);
    REQUIRE(canvas->target(pixels.data(), 256, 256, 256, ColorSpace::ABGR8888) == Result::Success);
    REQUIRE(canvas->add(paint) == Result::Success);
    REQUIRE(canvas->draw(true) == Result::Success);
    REQUIRE(canvas->sync() == Result::Success);
    return pixels;
}

std::vector<uint32_t> renderText(const char* name, const std::vector<char>& data, const char* value)
{
    REQUIRE(Text::load(name, data.data(), data.size(), "ttf", true) == Result::Success);
    auto text = Text::gen();
    REQUIRE(text);
    REQUIRE(text->font(name) == Result::Success);
    REQUIRE(text->size(40) == Result::Success);
    REQUIRE(text->fill(255, 255, 255) == Result::Success);
    REQUIRE(text->text(value) == Result::Success);
    auto pixels = render(text);
    REQUIRE(Text::load(name, nullptr, 0) == Result::Success);
    return pixels;
}
}

TEST_CASE("FreeType renders OpenType outlines and missing glyphs", "[patches]")
{
    Engine engine;
    auto data = fontData("THORVG_TEST_OTF");
    for (const auto* value : {"ThorVG AV", "\xF4\x8F\xBF\xBF"}) {
        auto pixels = renderText("otf", data, value);
        REQUIRE(std::any_of(pixels.begin(), pixels.end(), [](uint32_t pixel) { return pixel != 0; }));
    }
}

TEST_CASE("TTC and OTC first faces render like standalone fonts", "[patches]")
{
    Engine engine;
    for (const auto* variable : {"THORVG_TEST_TTF", "THORVG_TEST_OTF"}) {
        auto data = fontData(variable);
        auto expected = renderText("standalone", data, "ThorVG AV");
        REQUIRE(std::any_of(expected.begin(), expected.end(), [](uint32_t pixel) { return pixel != 0; }));
        REQUIRE(renderText("collection", collection(data), "ThorVG AV") == expected);
    }
}

TEST_CASE("Malformed font collection headers are rejected", "[patches]")
{
    Engine engine;
    auto valid = collection(fontData("THORVG_TEST_TTF"));
    auto check = [](const std::vector<char>& data) {
        REQUIRE(Text::load("invalid-collection", data.data(), data.size(), "ttf", true) != Result::Success);
    };
    for (auto size : {4u, 8u, 12u, 15u}) check({valid.begin(), valid.begin() + size});
    auto data = valid;
    write32(data.data() + 8, 0);
    check(data);
    for (auto offset : {uint32_t(valid.size()), uint32_t(valid.size() - 11), 0xFFFFFFFFu}) {
        data = valid;
        write32(data.data() + 12, offset);
        check(data);
    }
}

TEST_CASE("Transparent SVG fill and stroke preserve the background", "[patches]")
{
    Engine engine;
    for (const auto* attribute : {"fill", "stroke"}) {
        for (const auto* color : {"transparent", "TrAnSpArEnT"}) {
            std::string svg = "<svg xmlns='http://www.w3.org/2000/svg' width='256' height='256'>"
                              "<rect width='256' height='256' fill='red'/>"
                              "<g fill='blue' stroke='blue' fill-opacity='1' stroke-opacity='1'>"
                              "<rect x='32' y='32' width='192' height='192' stroke-width='32' ";
            if (std::strcmp(attribute, "stroke") == 0) svg += "fill='none' ";
            svg += std::string(attribute) + "='" + color + "'/></g></svg>";
            auto picture = Picture::gen();
            REQUIRE(picture);
            REQUIRE(picture->load(svg.c_str(), svg.size(), "svg", nullptr, true) == Result::Success);
            auto pixels = render(picture);
            REQUIRE(pixels[128 * 256 + 128] == 0xFF0000FFu);
            if (std::strcmp(attribute, "stroke") == 0) REQUIRE(pixels[32 * 256 + 128] == 0xFF0000FFu);
        }
    }
}
