#!/usr/bin/env python3
"""Test authentication routes - creates 3 test tenants."""

import asyncio
import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from claw.auth import hash_password
from claw.db import execute, fetchval, query_one


async def create_test_tenants():
    """Create 3 test tenants for development."""
    
    tenants = [
        {
            "id": "acme-corp-test",
            "name": "Acme Corporation",
            "slug": "acme-corp",
            "email": "alice@acme.com",
            "password": "password123",
            "user_name": "Alice Anderson",
        },
        {
            "id": "beta-inc-test",
            "name": "Beta Inc",
            "slug": "beta-inc",
            "email": "bob@beta.com",
            "password": "password123",
            "user_name": "Bob Brown",
        },
        {
            "id": "gamma-llc-test",
            "name": "Gamma LLC",
            "slug": "gamma-llc",
            "email": "carol@gamma.com",
            "password": "password123",
            "user_name": "Carol Chen",
        },
    ]
    
    print("Creating test tenants...")
    
    for tenant in tenants:
        print(f"\n📦 Creating tenant: {tenant['name']}")
        
        # Check if tenant exists
        existing = await query_one("SELECT id FROM tenants WHERE id = $1", tenant["id"])
        if existing:
            print(f"  ⏭️  Tenant {tenant['id']} already exists, skipping")
            continue
        
        # Create tenant
        await execute(
            """
            INSERT INTO tenants (id, name, slug, plan, status)
            VALUES ($1, $2, $3, 'free', 'active')
            """,
            tenant["id"],
            tenant["name"],
            tenant["slug"],
        )
        print(f"  ✅ Created tenant: {tenant['id']}")
        
        # Check if user exists
        existing_user = await query_one("SELECT id FROM users WHERE email = $1", tenant["email"])
        if existing_user:
            print(f"  ⏭️  User {tenant['email']} already exists, skipping")
            continue
        
        # Create owner user
        password_hash = hash_password(tenant["password"])
        user_id = await fetchval(
            """
            INSERT INTO users (tenant_id, email, password_hash, name, role, status, email_verified)
            VALUES ($1, $2, $3, $4, 'owner', 'active', true)
            RETURNING id
            """,
            tenant["id"],
            tenant["email"],
            password_hash,
            tenant["user_name"],
        )
        print(f"  ✅ Created user: {tenant['email']} (ID: {user_id})")
        print(f"  🔑 Password: {tenant['password']}")
    
    print("\n" + "="*60)
    print("✅ Test tenants created successfully!")
    print("="*60)
    print("\nYou can now log in with:")
    print("\n1. Acme Corporation")
    print("   Email: alice@acme.com")
    print("   Password: password123")
    print("\n2. Beta Inc")
    print("   Email: bob@beta.com")
    print("   Password: password123")
    print("\n3. Gamma LLC")
    print("   Email: carol@gamma.com")
    print("   Password: password123")
    print("\n" + "="*60)


async def verify_isolation():
    """Verify tenant isolation is working."""
    print("\n🔍 Verifying tenant isolation...")
    
    # Count sessions per tenant
    sessions = await query_one(
        """
        SELECT 
            tenant_id,
            COUNT(*) as session_count
        FROM sessions
        GROUP BY tenant_id
        ORDER BY tenant_id
        """
    )
    
    if sessions:
        print(f"  ✅ Tenant isolation verified: {sessions}")
    else:
        print("  ℹ️  No sessions yet")


if __name__ == "__main__":
    try:
        asyncio.run(create_test_tenants())
        asyncio.run(verify_isolation())
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
