#pragma once

#include <bgfx/pbr.h>
#include <cmath>
#include <numbers>
#include <vector>

namespace shapes
{
    using Mesh = std::vector<bgfx::pbr::SurfaceVertex>;

    // Bound each expanded triangle list to 96 MiB in this sample. Invalid
    // dimensions and resolutions return an empty mesh before allocation.
    inline constexpr unsigned maxCells = 524288;

    inline Mesh sphere(unsigned slices, unsigned stacks)
    {
        if (slices < 3 || stacks < 2 || slices > maxCells / (stacks-1))
            return {};
        Mesh mesh;
        mesh.reserve(6*slices*(stacks-1));
        const auto ring = [=](unsigned column, unsigned row) {
            const double u = double(column) / slices;
            const double v = double(row) / stacks;
            // Duplicate the back seam at U=1 with exactly the U=0 position.
            const double azimuth = std::numbers::pi * (column == slices ? -1.0 : 2*u - 1);
            const double polar = std::numbers::pi * v;
            const double radius = std::sin(polar);
            const float x = float(radius * std::sin(azimuth));
            const float y = float(std::cos(polar));
            const float z = float(radius * std::cos(azimuth));
            return Mesh::value_type{{x,y,z}, {x,y,z}, {float(u),float(v)}};
        };

        for (unsigned i = 0; i < slices; ++i)
        {
            // Each pole belongs to one triangle per slice. Center its UV
            // in that slice so no interpolation crosses the back seam.
            const float middle = float((i + 0.5) / slices);
            auto left = ring(i,1);
            auto right = ring(i+1,1);
            mesh.insert(mesh.end(), {{{0,1,0}, {0,1,0}, {middle,0}}, left, right});
            for (unsigned j = 2; j < stacks; ++j)
            {
                const auto lowerLeft = ring(i,j);
                const auto lowerRight = ring(i+1,j);
                mesh.insert(mesh.end(), {left,lowerLeft,right, right,lowerLeft,lowerRight});
                left = lowerLeft;
                right = lowerRight;
            }
            mesh.insert(mesh.end(), {left, {{0,-1,0}, {0,-1,0}, {middle,1}}, right});
        }
        return mesh;
    }

    inline Mesh sweep(float halfWidth, float halfHeight, unsigned steps)
    {
        // Subnormal dimensions can collapse adjacent positions to one point.
        if (!std::isnormal(halfWidth) || !std::isnormal(halfHeight)
        ||  halfWidth <= 0 || halfHeight <= 0 || steps < 2 || steps > maxCells)
            return {};
        Mesh mesh;
        mesh.reserve(6*steps);
        const auto edge = [=](unsigned row, bool right) {
            const double angle = std::numbers::pi * (double(row)/steps - 0.5);
            const float y = float(std::sin(angle));
            const float z = row == 0 || row == steps ? 0.f : float(std::cos(angle));
            return Mesh::value_type{
                {right ? halfWidth : -halfWidth, halfHeight*y, halfHeight*z},
                {0,y,z}, {(right ? 255.5f : 0.5f)/256, 0.5f}
            };
        };
        auto left = edge(0,false);
        auto right = edge(0,true);
        for (unsigned i = 1; i <= steps; ++i)
        {
            const auto upperLeft = edge(i,false);
            const auto upperRight = edge(i,true);
            mesh.insert(mesh.end(), {left,right,upperLeft, upperLeft,right,upperRight});
            left = upperLeft;
            right = upperRight;
        }
        return mesh;
    }
}
