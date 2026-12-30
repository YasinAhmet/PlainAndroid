package app.plain.maps

/*
 * One sync service per city, each in its own process (":istanbul", ":ankara" …), where [City.id] is that city (set by Plain Maps'
 * Application). So several cities can sync at once and a big import never shares memory with the map.
 */

class IstanbulSyncService : SyncService()
class AnkaraSyncService : SyncService()
class IzmirSyncService : SyncService()
class KocaeliSyncService : SyncService()
class AntalyaSyncService : SyncService()
