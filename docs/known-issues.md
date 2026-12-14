---
title: Known issues
layout: default
nav_order: 12
---

# Known issues

A limit that cannot rest because the price-level queue or the order pool is full is reported as `dropped_volume` and increments `capacity_reject_count()`. With strict capacity enabled, that path throws. The Python research binding enables strict capacity. Market, IOC, and FOK remainders are still reported as `dropped_volume` and are not capacity failures.

The research feeder repairs an empty side and a spread wider than 30 ticks by posting exogenous size. Those repairs are counted. They are a simulator limitation, not a matching-engine bug.
