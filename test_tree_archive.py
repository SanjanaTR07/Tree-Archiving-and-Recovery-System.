import random, unittest
from tree_archive import *


def random_tree(n, rnd):
    if n == 0:
        return None
    root = Node("n0"); nodes = [root]
    while len(nodes) < n:
        p = rnd.choice(nodes)
        side = rnd.choice(["left", "right"])
        if getattr(p, side) is None:
            c = Node(f"n{len(nodes)} x:-#")  # awkward label chars on purpose
            setattr(p, side, c); nodes.append(c)
    return root


class RoundTrip(unittest.TestCase):
    def test_statement_example(self):
        t = parse_nested("A(B(#,D),C)")
        r = deserialize(serialize(t))
        self.assertEqual(preorder(r), list("ABDC"))
        self.assertEqual(inorder(r), list("BDAC"))
        self.assertIsNone(r.left.left); self.assertEqual(r.left.right.label, "D")
        self.assertTrue(same_shape(t, r))

    def test_left_only_vs_right_only_differ(self):
        l, r = parse_nested("A(B,#)"), parse_nested("A(#,B)")
        self.assertNotEqual(serialize(l), serialize(r))
        self.assertFalse(same_shape(deserialize(serialize(l)), deserialize(serialize(r))))
        self.assertIsNone(deserialize(serialize(l)).right)

    def test_empty_and_single(self):
        self.assertIsNone(deserialize(serialize(None)))
        self.assertEqual(preorder(deserialize(serialize(Node("X")))), ["X"])

    def test_random_trees(self):
        rnd = random.Random(7)
        for n in [0, 1, 2, 5, 50, 300, 2000]:
            for _ in range(5):
                t = random_tree(n, rnd)
                self.assertTrue(same_shape(t, deserialize(serialize(t))))

    def test_deep_skewed_2000(self):
        root = cur = Node("0")
        for i in range(1, 2000):
            cur.right = Node(str(i)); cur = cur.right
        r = deserialize(serialize(root))
        self.assertEqual(count_nodes(r), 2000)
        self.assertTrue(same_shape(root, r))

    def test_too_large(self):
        with self.assertRaises(ValueError):
            serialize(random_tree(2001, random.Random(1)))


class Damaged(unittest.TestCase):
    good = serialize(parse_nested("A(B(#,D),C)"))

    def bad(self, text, fragment=""):
        with self.assertRaises(FormatError) as cm:
            deserialize(text)
        self.assertIn(fragment, str(cm.exception))

    def test_cases(self):
        L = self.good.split("\n")
        self.bad("", "empty")
        self.bad("hello\n", "header")
        self.bad("MTREE 1\n", "nodes")
        self.bad("MTREE 1\nnodes x\n", "not a number")
        self.bad("MTREE 1\nnodes 99999\n", "outside")
        self.bad("\n".join(L[:6]) + "\n", "truncated")          # cut mid-tree, no end
        self.bad("\n".join(L[:-4] + [L[-2]]) + "\n", "incomplete")
        self.bad("\n".join(L[:4] + L[5:]), "")                  # '-' removed
        self.bad(self.good.replace("N 1:C", "N 1:Z"), "checksum")
        self.bad(self.good.replace("N 1:C", "N 2:C"), "length")
        self.bad(self.good.replace("N 1:C", "Q C"), "unrecognised")
        self.bad(self.good.replace("nodes 4", "nodes 3"), "more nodes")
        self.bad(self.good.replace("nodes 4", "nodes 5"), "declared 5")
        self.bad("\n".join(L[:-2] + ["-", L[-2]]) + "\n", "extra data")
        self.bad(self.good + "junk\n", "after 'end'")

    def test_every_single_line_deletion_rejected(self):
        L = self.good.split("\n")[:-1]
        for i in range(len(L)):
            with self.assertRaises(FormatError):
                deserialize("\n".join(L[:i] + L[i + 1:]) + "\n")


if __name__ == "__main__":
    unittest.main()
