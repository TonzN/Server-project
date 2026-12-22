import asyncpg as pg
import os

class PoolManager:
    """Manages multiple database connection pools. 
     Allows for dynamic addition and retrieval of pools."""
    def __init__(self):
        self._pools = {}
    
    async def initialize(self, pool_name="main_pool"):
        pool = await setup_db_connectionpool()
        self.add_pool(pool_name, pool)

    def add_pool(self, name, pool):
        if name not in self._pools:
            self._pools[name] = pool
        else:
            raise RuntimeError("PoolManager->add_pool->Pool already exists")

    def get_pool(self, name, ignore=True):
        """Get a async pool by name. If the pool does not exist, raise an error or return None."""
        if name in self._pools:
            return self._pools[name]
        elif ignore == False:
            raise RuntimeError("PoolManager->get_pool->Pool not found")
        else:
            return None
    
    def get_sync_pool(self, name):
        """Get a sync pool by name."""
        if name in self._pools:
            return self._pools[name]
        else:
            raise RuntimeError("PoolManager->get_sync_pool->Pool not found")
        
async def setup_db_connectionpool():
    """Set up a connection pool to the database.  """
    try:
        pool = await pg.create_pool(
            host=os.getenv("SERVER4_DB_HOST", "127.0.0.1"),
            port=int(os.getenv("SERVER4_DB_PORT", "5432")),
            database=os.getenv("SERVER4_DB_NAME", "database"),
            user=os.getenv("SERVER4_DB_USER", "toni"),
            password=os.getenv("SERVER4_DB_PASSWORD", "1234")
        )
        return pool
        
    except Exception as e:
        print(f"setup_db_connectionpool->Database connection pool error: {e}")
        return None
