// SDCC's Z80 allocator prunes the candidate list repeatedly. When several
// allocations have the same estimated cost, the order of the survivors can
// change later code generation. Use the median-of-three partition order of
// Debian's libstdc++ instead of Emscripten libc++'s nth_element tie handling.
static void select_assignments(assignment_rep *first, assignment_rep *nth, assignment_rep *last)
{
    if (nth == last) return;
    unsigned budget = 0;
    for (size_t width = last - first; width > 1; width /= 2)
        budget += 2;
    while (last - first > 3) {
        if (!budget--) {
            std::nth_element(first, nth, last);
            return;
        }
        auto a = first + 1, b = first + (last - first) / 2, c = last - 1;
        auto pivot = *a < *b ? (*b < *c ? b : *a < *c ? c : a)
                             : (*a < *c ? a : *b < *c ? c : b);
        std::iter_swap(first, pivot);
        auto left = first + 1, right = last;
        while (true) {
            while (*left < *first) ++left;
            do { --right; } while (*first < *right);
            if (left >= right) break;
            std::iter_swap(left++, right);
        }
        if (nth < left) last = left;
        else first = left;
    }
    for (auto i = first + 1; i < last; ++i)
        for (auto j = i; j > first && *j < j[-1]; --j)
            std::iter_swap(j, j - 1);
}
