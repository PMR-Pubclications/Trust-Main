cmake_minimum_required(VERSION 3.18)
project(TrustMainAudioVideoEngine LANGUAGES CXX)

enable_testing()
add_subdirectory(
    "${CMAKE_CURRENT_SOURCE_DIR}/../../vendor/AudioVideoEngine-CPP"
    "${CMAKE_CURRENT_BINARY_DIR}/AudioVideoEngine-CPP"
)
