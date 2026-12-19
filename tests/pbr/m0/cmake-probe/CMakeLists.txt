cmake_minimum_required(VERSION 3.21)
project(m0_resolution LANGUAGES C CXX)

if(NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "This probe checks Visual Studio x64 link maps")
endif()

# Reject substitutions before the external project has a chance to fetch sources.
foreach(name IN ITEMS bgfx bx bimg)
    string(TOUPPER "${name}" key)
    file(REAL_PATH "${CMAKE_CURRENT_LIST_DIR}/../../../../../${name}" expected)
    file(REAL_PATH "${${key}_DIR}" selected)
    if(NOT selected STREQUAL expected)
        message(FATAL_ERROR "M0 rejected ${key}_DIR outside the verified sibling layout")
    endif()
endforeach()

set(FETCHCONTENT_FULLY_DISCONNECTED ON CACHE BOOL "" FORCE)
set(FETCHCONTENT_UPDATES_DISCONNECTED ON CACHE BOOL "" FORCE)
set(BGFX_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(BGFX_BUILD_TOOLS OFF CACHE BOOL "" FORCE)
set(BGFX_CUSTOM_TARGETS OFF CACHE BOOL "" FORCE)
set(BGFX_INSTALL OFF CACHE BOOL "" FORCE)
add_subdirectory("${M0_CMAKE_SOURCE}" upstream EXCLUDE_FROM_ALL)

add_executable(m0-resolution probe.cpp)
target_compile_features(m0-resolution PRIVATE cxx_std_20)
target_link_libraries(m0-resolution PRIVATE bgfx bx)
target_link_options(m0-resolution PRIVATE /INCREMENTAL:NO "/MAP:${CMAKE_CURRENT_BINARY_DIR}/m0-resolution.map")
