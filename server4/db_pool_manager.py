import logging
from loads import runtime_settings

import asyncpg as pg

logger = logging.getLogger(__name__)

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
        settings = runtime_settings()
        pool = await pg.create_pool(
            host=settings["SERVER4_DB_HOST"],
            port=int(settings["SERVER4_DB_PORT"]),
            database=settings["SERVER4_DB_NAME"],
            user=settings["SERVER4_DB_USER"],
            password=settings["SERVER4_DB_PASSWORD"],
            command_timeout=15,
            # PostgreSQL itself ends slow queries and forgotten transactions, so none can hold the pool.
            server_settings={"statement_timeout": "10000", "idle_in_transaction_session_timeout": "30000"},
        )
        return pool
        
    except Exception as e:
        logger.warning("event=setup_db_connectionpool_failed error=%s", type(e).__name__)
        return None
