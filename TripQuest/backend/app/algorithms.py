"""Independent graph experiments and open-route ordering, no map-provider claims."""
import heapq
import math


def shortest_path(edges, start, target, blocked=()):
    graph = {}
    for u, v, weight in edges:
        if not math.isfinite(weight) or weight < 0:
            raise ValueError('Dijkstra 仅支持有限非负边权')
        if (u, v) not in blocked:
            graph.setdefault(u, []).append((v, weight))
    dist, prev, heap = {start: 0}, {}, [(0, start)]
    while heap:
        cost, node = heapq.heappop(heap)
        if cost != dist[node]:
            continue
        if node == target:
            path = [node]
            while node in prev:
                node = prev[node]
                path.append(node)
            return {'status': 'ok', 'distance': cost, 'path': path[::-1]}
        for nxt, weight in graph.get(node, []):
            candidate = cost + weight
            if candidate < dist.get(nxt, math.inf):
                dist[nxt], prev[nxt] = candidate, node
                heapq.heappush(heap, (candidate, nxt))
    return {'status': 'unreachable', 'distance': None, 'path': []}


def optimize_order(stops, origin):
    # Stay within contiguous period groups; locked stops are fixed boundaries.
    def distance(a, b):
        return math.hypot(a['x'] - b['x'], a['y'] - b['y'])

    def total(order):
        return sum(distance(a, b) for a, b in zip([origin] + order, order))

    ordered, current, index = [], origin, 0
    while index < len(stops):
        if stops[index]['order_locked']:
            current = stops[index]
            ordered.append(current)
            index += 1
            continue
        end = index + 1
        while end < len(stops) and not stops[end]['order_locked'] and stops[end]['period'] == stops[index]['period']:
            end += 1
        group = stops[index:end].copy()
        while group:
            nxt = min(group, key=lambda s: distance(current, s))
            group.remove(nxt)
            ordered.append(nxt)
            current = nxt
        index = end
    return ordered if total(ordered) < total(stops) else stops
