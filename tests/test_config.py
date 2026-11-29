import unittest

from stskit.dispo.config import Config


class TestConfig(unittest.TestCase):
    def setUp(self):
        """Set up test fixtures before each test method."""
        self.config = Config()
    
    def test_sort_config_simple_dict(self):
        """
        Test sorting of simple dictionary

        Note:
            `assertEqual` does not check the order of keys in a dictionary.
        """
        data = {'c': 3, 'a': 1, 'b': 2}
        result = self.config.sort_config(data)
        expected = {'a': 1, 'b': 2, 'c': 3}
        self.assertEqual(result, expected)
        self.assertEqual(result, data)
        data_keys = list(data.keys())
        result_keys = list(result.keys())
        expected_keys = list(expected.keys())
        self.assertEqual(result_keys, expected_keys)
        self.assertNotEqual(result_keys, data_keys)

    def test_sort_config_nested_dict(self):
        """Test sorting of nested dictionaries"""
        data = {
            'z': {'c': 3, 'a': 1},
            'a': {'y': 2, 'b': 4}
        }
        result = self.config.sort_config(data)
        expected = {
            'a': {'b': 4, 'y': 2},
            'z': {'a': 1, 'c': 3}
        }
        self.assertEqual(result, expected)
    
    def test_sort_config_list_with_named_dicts(self):
        """Test sorting of list containing dictionaries with 'name' key"""
        data = [
            {'name': 'Charlie', 'value': 3},
            {'name': 'Alice', 'value': 1},
            {'name': 'Bob', 'value': 2}
        ]
        result = self.config.sort_config(data)
        expected = [
            {'name': 'Alice', 'value': 1},
            {'name': 'Bob', 'value': 2},
            {'name': 'Charlie', 'value': 3}
        ]
        self.assertEqual(result, expected)
    
    def test_sort_config_list_with_mixed_items(self):
        """Test sorting of list with mixed item types (should not sort by name)"""
        data = [3, 1, 2]
        result = self.config.sort_config(data)
        expected = [3, 1, 2]
        self.assertEqual(result, expected)
    
    def test_sort_config_list_with_non_dict_items(self):
        """Test sorting of list with non-dict items"""
        data = ['c', 'a', 'b']
        result = self.config.sort_config(data)
        expected = ['c', 'a', 'b']
        self.assertEqual(result, expected)
    
    def test_sort_config_complex_structure(self):
        """Test sorting of complex nested structure"""
        data = {
            'z': [
                {'name': 'Charlie', 'data': 3},
                {'name': 'Alice', 'data': 1}
            ],
            'a': {
                'z': {'c': 3, 'a': 1},
                'a': {'y': 2, 'b': 4}
            }
        }
        result = self.config.sort_config(data)
        expected = {
            'a': {
                'a': {'b': 4, 'y': 2},
                'z': {'a': 1, 'c': 3}
            },
            'z': [
                {'name': 'Alice', 'data': 1},
                {'name': 'Charlie', 'data': 3}
            ]
        }
        self.assertEqual(result, expected)
    
    def test_sort_config_empty_structures(self):
        """Test sorting of empty structures"""
        # Empty dict
        result = self.config.sort_config({})
        self.assertEqual(result, {})
        
        # Empty list
        result = self.config.sort_config([])
        self.assertEqual(result, [])
        
        # Nested empty dict
        result = self.config.sort_config({'empty': {}})
        expected = {'empty': {}}
        self.assertEqual(result, expected)
        
        # List with empty dict
        result = self.config.sort_config([{}])
        self.assertEqual(result, [{}])


if __name__ == '__main__':
    unittest.main()
