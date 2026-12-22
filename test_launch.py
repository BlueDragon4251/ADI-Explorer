import unittest
from launch import arguments


class Modes(unittest.TestCase):
    def test_routes(self):
        for mode in ('--ask','--gui','--mount'):
            self.assertEqual(arguments([mode,'C:/a b.ADI']),(mode,'C:/a b.ADI'))
        self.assertEqual(arguments(['a.adi']),('--ask','a.adi'))
        with self.assertRaises(ValueError):
            arguments(['--gui','--mount','a.adi'])
