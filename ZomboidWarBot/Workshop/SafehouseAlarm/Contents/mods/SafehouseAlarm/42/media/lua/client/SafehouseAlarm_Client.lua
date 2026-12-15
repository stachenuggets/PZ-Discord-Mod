-- Tells the server "I fired a gun". The server works out everything else.
local lastSent = {}

local function onAttack(player, weapon)
    if not isClient() then return end
    if not player or not weapon or not instanceof(player, "IsoPlayer") then return end
    if not player:isLocalPlayer() or not weapon:isRanged() then return end

    local id = player:getPlayerNum()
    local now = getTimestampMs()
    if lastSent[id] and now - lastSent[id] < 2000 then return end
    lastSent[id] = now
    sendClientCommand(player, "SafehouseAlarm", "shot", {})
end

-- Both fire around a shot; the throttle above removes the duplicate.
Events.OnWeaponSwing.Add(onAttack)
Events.OnWeaponSwingHitPoint.Add(onAttack)
