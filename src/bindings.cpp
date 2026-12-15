#include "core/limit_order_book.hpp"

#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include <cstdint>

namespace py = pybind11;

class Book
{
public:
    Book(std::size_t pool, std::uint32_t levels, std::uint32_t queue, std::uint64_t max_id)
        : ring_(65536),
          book_(raijin::BookConfig{pool, levels, queue, max_id}, &ring_)
    {
    }

    void set_strict_capacity(bool enabled) { book_.set_strict_capacity(enabled); }
    std::uint64_t capacity_reject_count() const { return book_.capacity_reject_count(); }

    py::dict add(std::uint64_t id, std::uint32_t price, std::uint32_t volume, bool is_buy, int type, int tif)
    {
        const auto result = book_.add_order(id, price, volume, is_buy, static_cast<raijin::OrderType>(type),
                                             static_cast<raijin::TimeInForce>(tif));
        py::dict out;
        out["valid"] = result.valid;
        out["accepted"] = result.accepted;
        out["matched"] = result.matched_volume;
        out["rested"] = result.rested_volume;
        out["dropped"] = result.dropped_volume;
        return out;
    }

    bool cancel(std::uint64_t id) { return book_.cancel_order(id); }
    bool reduce(std::uint64_t id, std::uint32_t volume) { return book_.reduce_volume(id, volume); }
    bool live(std::uint64_t id) const { return book_.order_live(id); }

    py::object best_bid() const
    {
        if (!book_.has_best_bid())
        {
            return py::none();
        }
        return py::int_(book_.best_bid_tick());
    }

    py::object best_ask() const
    {
        if (!book_.has_best_ask())
        {
            return py::none();
        }
        return py::int_(book_.best_ask_tick());
    }

    py::tuple queue(std::uint64_t id) const
    {
        const auto state = book_.queue_state(id);
        return py::make_tuple(state.live, state.is_buy, state.price_tick, state.volume, state.volume_ahead,
                              state.orders_ahead);
    }

    py::tuple depth(std::uint32_t n) const
    {
        std::vector<raijin::LimitOrderBook::LevelView> bids;
        std::vector<raijin::LimitOrderBook::LevelView> asks;
        book_.depth(n, bids, asks);
        py::list bid_levels;
        py::list ask_levels;
        for (const auto &level : bids)
        {
            bid_levels.append(py::make_tuple(level.price_tick, level.volume));
        }
        for (const auto &level : asks)
        {
            ask_levels.append(py::make_tuple(level.price_tick, level.volume));
        }
        return py::make_tuple(bid_levels, ask_levels);
    }

    py::list drain()
    {
        py::list out;
        raijin::ExecutionReceipt receipt{};
        while (ring_.pop(receipt))
        {
            out.append(py::make_tuple(receipt.maker_order_id, receipt.taker_order_id, receipt.price_tick,
                                      receipt.executed_volume));
        }
        return out;
    }

private:
    raijin::RingBuffer<raijin::ExecutionReceipt> ring_;
    raijin::LimitOrderBook book_;
};

PYBIND11_MODULE(raijin_core, module)
{
    py::class_<Book>(module, "Book")
        .def(py::init<std::size_t, std::uint32_t, std::uint32_t, std::uint64_t>())
        .def("set_strict_capacity", &Book::set_strict_capacity)
        .def("capacity_reject_count", &Book::capacity_reject_count)
        .def("add", &Book::add)
        .def("cancel", &Book::cancel)
        .def("reduce", &Book::reduce)
        .def("live", &Book::live)
        .def("best_bid", &Book::best_bid)
        .def("best_ask", &Book::best_ask)
        .def("queue", &Book::queue)
        .def("depth", &Book::depth)
        .def("drain", &Book::drain);
}
