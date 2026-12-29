-- Jeeve's Claims stops strangers forcing a claim's doors and windows with a crowbar, even
-- during a war. This lifts that for a safehouse while a war on it is running. Runs on the
-- server (which decides) and on clients (which show the option). Does nothing without Jeeves.
local installed = false

-- isWarStarted is the check the game uses to let people into a safehouse during a war. It
-- covers the attacker's whole faction, and ends with the war.
local function atWar(player, object)
    local house = JeevesClaims.Codes.houseOf(object)
    if not house then return false end
    -- Members keep the rights the owner gave them.
    if JeevesClaims.Access.flagsFor(house, player) ~= nil then return false end
    return WarManager.isWarStarted(house:getOnlineID(), player:getUsername())
end

local function install()
    if installed or not JeevesClaims then return end
    installed = true

    local access, codes = JeevesClaims.Access, JeevesClaims.Codes
    if not (access and access.forceRefusal and access.flagsFor and codes and codes.houseOf) then
        print("[SafehouseAlarm] WARNING: Jeeve's Claims has changed, so crowbars stay blocked during wars")
        return
    end

    local original = access.forceRefusal
    access.forceRefusal = function(player, object)
        local refusal = original(player, object)
        if not refusal then return nil end
        local ok, allowed = pcall(atWar, player, object)
        if ok and allowed then return nil end
        return refusal -- on any error, Jeeves' own answer stands
    end
    print("[SafehouseAlarm] Crowbars allowed on Jeeve's Claims safehouses during wars")
end

-- Jeeves defines forceRefusal while files are still loading, so wait until they all have.
Events.OnServerStarted.Add(install)
Events.OnGameStart.Add(install)
