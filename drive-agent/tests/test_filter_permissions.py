"""
Tests for filter_files_by_permission_type function
Run with: python -m pytest tests/test_filter_permissions.py -v
Or simply: python tests/test_filter_permissions.py
"""

import sys
import os

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.drive_tools import (
    filter_files_by_permission_type,
    get_files_with_public_permissions,
)


# Test data - simulating files from Google Drive API
SAMPLE_FILES = [
    {
        "id": "file_1",
        "name": "Public Document.doc",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
            {"id": "anyone_perm", "role": "reader", "type": "anyone"},
        ],
    },
    {
        "id": "file_2",
        "name": "Domain Shared File.xlsx",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
            {"id": "domain_perm", "role": "reader", "type": "domain"},
        ],
    },
    {
        "id": "file_3",
        "name": "User Shared File.pptx",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
            {"id": "user_perm", "role": "writer", "type": "user"},
        ],
    },
    {
        "id": "file_4",
        "name": "Private File.txt",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
        ],
    },
    {
        "id": "file_5",
        "name": "Group Shared File.pdf",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
            {"id": "group_perm", "role": "reader", "type": "group"},
        ],
    },
    {
        "id": "file_6",
        "name": "Multi Permission File.doc",
        "permissions": [
            {"id": "owner_perm", "role": "owner", "type": "user"},
            {"id": "domain_perm", "role": "reader", "type": "domain"},
            {"id": "anyone_perm", "role": "reader", "type": "anyone"},
        ],
    },
]


def test_filter_anyone():
    """Test filtering for 'anyone' type (anyoneWithLink)"""
    print("\n🔍 Testing filter_type='anyone'...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="anyone")

    print(f"   Found {len(result)} files with 'anyone' permissions")
    for f in result:
        print(f"   - {f['name']}")

    # Should find: file_1 (Public Document) and file_6 (Multi Permission)
    assert len(result) == 2
    file_names = [f["name"] for f in result]
    assert "Public Document.doc" in file_names
    assert "Multi Permission File.doc" in file_names
    print("   ✅ PASSED")


def test_filter_domain():
    """Test filtering for 'domain' type (organization sharing)"""
    print("\n🔍 Testing filter_type='domain'...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="domain")

    print(f"   Found {len(result)} files with 'domain' permissions")
    for f in result:
        print(f"   - {f['name']}")

    # Should find: file_2 (Domain Shared) and file_6 (Multi Permission)
    assert len(result) == 2
    file_names = [f["name"] for f in result]
    assert "Domain Shared File.xlsx" in file_names
    assert "Multi Permission File.doc" in file_names
    print("   ✅ PASSED")


def test_filter_all():
    """Test filtering for 'all' types (any non-owner sharing)"""
    print("\n🔍 Testing filter_type='all'...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="all")

    print(f"   Found {len(result)} files with any sharing permissions")
    for f in result:
        print(f"   - {f['name']}")

    # Should find all except file_4 (Private File - only owner)
    assert len(result) == 5
    file_names = [f["name"] for f in result]
    assert "Private File.txt" not in file_names
    print("   ✅ PASSED")


def test_filter_external():
    """Test filtering for 'external' type"""
    print("\n🔍 Testing filter_type='external'...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="external")

    print(f"   Found {len(result)} files with external permissions")
    for f in result:
        print(f"   - {f['name']}")

    # Should find files with 'anyone' type
    assert len(result) == 2
    print("   ✅ PASSED")


def test_backward_compatibility():
    """Test that get_files_with_public_permissions still works"""
    print("\n🔍 Testing backward compatibility (get_files_with_public_permissions)...")

    result = get_files_with_public_permissions(SAMPLE_FILES)

    print(f"   Found {len(result)} public files")

    # Should behave same as filter_type="anyone"
    assert len(result) == 2
    print("   ✅ PASSED")


def test_empty_input():
    """Test with empty input"""
    print("\n🔍 Testing empty input...")

    result = filter_files_by_permission_type([], filter_type="all")
    assert result == []

    result = filter_files_by_permission_type(None, filter_type="all")
    assert result == []

    print("   ✅ PASSED")


def test_invalid_filter_type():
    """Test with invalid filter type (should default to 'anyone')"""
    print("\n🔍 Testing invalid filter_type...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="invalid")

    # Should default to 'anyone' behavior
    assert len(result) == 2
    print("   ✅ PASSED (defaulted to 'anyone')")


def test_matching_permissions_included():
    """Test that matching_permissions are included in result"""
    print("\n🔍 Testing matching_permissions in result...")

    result = filter_files_by_permission_type(SAMPLE_FILES, filter_type="domain")

    for f in result:
        assert "matching_permissions" in f
        assert "matched_filter" in f
        assert f["matched_filter"] == "domain"
        print(
            f"   - {f['name']}: {len(f['matching_permissions'])} matching permission(s)"
        )

    print("   ✅ PASSED")


def run_all_tests():
    """Run all tests"""
    print("=" * 60)
    print("🧪 Running filter_files_by_permission_type tests")
    print("=" * 60)

    tests = [
        test_filter_anyone,
        test_filter_domain,
        test_filter_all,
        test_filter_external,
        test_backward_compatibility,
        test_empty_input,
        test_invalid_filter_type,
        test_matching_permissions_included,
    ]

    passed = 0
    failed = 0

    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"   ❌ FAILED: {e}")
            failed += 1
        except Exception as e:
            print(f"   ❌ ERROR: {e}")
            failed += 1

    print("\n" + "=" * 60)
    print(f"📊 Results: {passed} passed, {failed} failed")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
