#include <cstdio>
#include <vector>

#include "opencv2/core.hpp"
#include "opencv2/highgui.hpp"
#include "opencv2/imgproc.hpp"

int main() {
    cv::Mat src(32, 32, CV_8UC3);
    for (int y = 0; y < src.rows; ++y) {
        for (int x = 0; x < src.cols; ++x) {
            src.at<cv::Vec3b>(y, x) = cv::Vec3b(
                static_cast<unsigned char>(x * 8),
                static_cast<unsigned char>(y * 8),
                static_cast<unsigned char>((x + y) * 4));
        }
    }

    cv::Mat gray;
    cv::Mat blurred;
    cv::cvtColor(src, gray, cv::COLOR_BGR2GRAY);
    cv::GaussianBlur(gray, blurred, cv::Size(3, 3), 0.0);

    std::vector<unsigned char> png;
    if (!cv::imencode(".png", blurred, png) || png.empty()) {
        std::fprintf(stderr, "opencv-mobile smoke test: imencode failed\n");
        return 1;
    }

    cv::Mat decoded = cv::imdecode(png, cv::IMREAD_COLOR);
    if (decoded.empty() || decoded.cols != src.cols || decoded.rows != src.rows) {
        std::fprintf(stderr, "opencv-mobile smoke test: imdecode failed\n");
        return 1;
    }

    std::printf("opencv-mobile smoke test ok: %zu png bytes\n", png.size());
    return 0;
}
