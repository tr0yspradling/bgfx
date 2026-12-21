// Check the independent source reader against the analytical field, including its compact emitter.
#include "sky.h"

#include <iomanip>
#include <iostream>

int main(int argc, char** argv)
{
    reference::Sky sky;
    if (argc != 2 || !sky.load(argv[1]))
        return 1;

    std::cout << std::setprecision(17);
    for (reference::Vec d; std::cin >> d.x >> d.y >> d.z;)
    {
        if (std::abs(reference::dot(d,d)-1)>1.e-12)
            return 2;
        for (auto rgb : {sky.broad(d),sky.sun(d)})
            for (double x : rgb)
                std::cout << x << ' ';
        std::cout << '\n';
    }
    return std::cin.eof() ? 0 : 3;
}
