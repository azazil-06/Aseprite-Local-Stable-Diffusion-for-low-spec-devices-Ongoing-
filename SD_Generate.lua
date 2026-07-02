local SERVER = "http://127.0.0.1:8000"
local IS_WINDOWS = app.fs.pathSeparator == "\\"

local function tmpfile(name)
  return app.fs.joinPath(app.fs.tempPath, name)
end

local function writeText(path, text)
  local f = io.open(path, "w")
  f:write(text or "")
  f:close()
end

local function fileOk(path)
  return app.fs.isFile(path) and app.fs.fileSize(path) > 0
end

local function runSync(cmd)
  local p = io.popen(cmd .. " 2>&1")
  local out = p:read("a")
  p:close()
  return out
end

local function checkServer()
  local out = runSync(string.format('curl -s -o /dev/null -w "%%{http_code}" %s/health', SERVER))
  return out == "200"
end

local function sizeFromCombo(s)
  local w, h = s:match("(%d+)x(%d+)")
  return tonumber(w), tonumber(h)
end

local function runAsync(curlCmd, doneFile, logFile)
  if IS_WINDOWS then
    local scriptFile = tmpfile("sd_run.bat")
    writeText(scriptFile, curlCmd .. "\r\necho done> \"" .. doneFile .. "\"\r\n")
    local p = io.popen('start "" /B cmd /C "\"' .. scriptFile .. '\" > \"' .. logFile .. '\" 2>&1"')
    if p then p:close() end
  else
    local scriptFile = tmpfile("sd_run.sh")
    writeText(scriptFile, "#!/bin/sh\n" .. curlCmd .. "\ntouch '" .. doneFile .. "'\n")
    os.execute("chmod +x '" .. scriptFile .. "'")
    local p = io.popen("nohup sh '" .. scriptFile .. "' > '" .. logFile .. "' 2>&1 &")
    if p then p:close() end
  end
end

local dlg = Dialog("SD Generate")
local timer = nil
local SPINNER = { "|", "/", "-", "\\" }
local spinIdx = 1

local function setBusy(busy, text)
  dlg:modify{ id = "generate", enabled = not busy }
  dlg:modify{ id = "status", text = text or "" }
end

dlg:separator{ text = "Prompting" }
dlg:entry{ id = "prompt", label = "Prompt", text = "pixel, knight, hollow knight style" }
dlg:entry{ id = "negative", label = "Negative", text = "blurry, text, watermark, anti-aliasing" }

dlg:separator{ text = "Generation Mode" }
dlg:combobox{
  id = "mode",
  label = "Action",
  option = "Text -> New Sprite",
  options = { "Text -> New Sprite", "Text -> New Layer", "Image -> Image (current, new layer)", "Animate Current Sprite" }
}
dlg:slider{ id = "frames", label = "Anim Frames (2-8)", min = 2, max = 8, value = 4 }

dlg:separator{ text = "AI Settings (Quality)" }
dlg:slider{ id = "steps", label = "Quality Steps", min = 4, max = 50, value = 25 }
dlg:slider{ id = "cfg", label = "Prompt Adherence (CFG x10)", min = 10, max = 200, value = 75 }
dlg:slider{ id = "strength", label = "Change % (Img2Img/Anim)", min = 5, max = 100, value = 75 }
dlg:number{ id = "seed", label = "Seed (-1=random)", text = "-1", decimals = 0 }

dlg:separator{ text = "Pixel Art Style" }
dlg:combobox{
  id = "size",
  label = "Output Size",
  option = "128x128",
  options = { "32x32", "64x64", "128x128", "192x192", "256x256" }
}
dlg:slider{ id = "pixelsize", label = "Pixelate Factor", min = 1, max = 8, value = 1 }
dlg:slider{ id = "colors", label = "Palette colors (0=off)", min = 0, max = 64, value = 16 }
dlg:check{ id = "dither", label = "Dither", selected = false }

dlg:separator{ text = "Input Preview" }
dlg:canvas{
  id = "preview",
  width = 128,
  height = 128,
  onpaint = function(ev)
    local gc = ev.context
    local spr = app.activeSprite
    if spr then
      local img = Image(spr.width, spr.height)
      img:drawSprite(spr, app.activeFrame or 1)
      if spr.width > 128 or spr.height > 128 then
        local scale = math.min(128 / spr.width, 128 / spr.height)
        local w = math.max(1, math.floor(spr.width * scale))
        local h = math.max(1, math.floor(spr.height * scale))
        img:resize(w, h)
      end
      local x = math.floor((128 - img.width) / 2)
      local y = math.floor((128 - img.height) / 2)
      gc:drawImage(img, x, y)
    else
      gc:color(app.theme.color.window_face)
      gc:fillRect(Rectangle(0, 0, 128, 128))
    end
  end
}

dlg:separator()
dlg:label{ id = "status", label = "Status", text = "" }

local function importResult(outFile, mode, promptText, data)
  if not fileOk(outFile) then
    app.alert("Generation failed - check the server console / " .. tmpfile("sd_run.log"))
    return
  end
  if mode == "Text -> New Sprite" then
    app.open(outFile)
  elseif mode == "Animate Current Sprite" then
    local spr = app.activeSprite
    if not spr then
      app.open(outFile)
      return
    end
    local sheet = Image{ fromFile = outFile }
    local frames = data.frames or 4
    local w = sheet.width / frames
    local h = sheet.height
    
    app.transaction(function()
      local layer = spr:newLayer()
      layer.name = "Anim: " .. promptText:sub(1, 15)
      
      while #spr.frames < frames do
        spr:newEmptyFrame()
      end
      
      for i = 1, frames do
        local celImg = Image(w, h)
        celImg:drawImage(sheet, Point(-(i-1)*w, 0))
        local cel = spr:newCel(layer, i)
        cel.image = celImg
        cel.position = Point(0, 0)
      end
    end)
    app.refresh()
  else
    local spr = app.activeSprite
    if not spr then
      app.open(outFile)
      return
    end
    local img = Image{ fromFile = outFile }
    app.transaction(function()
      local layer = spr:newLayer()
      layer.name = "SD: " .. promptText:sub(1, 20)
      local cel = spr:newCel(layer, app.activeFrame or 1)
      cel.image = img
      cel.position = Point(0, 0)
    end)
    app.refresh()
  end
end

dlg:button{
  id = "generate",
  text = "Generate",
  onclick = function()
    if not checkServer() then
      app.alert("Can't reach SD server at " .. SERVER .. "\nStart it with: python server/app.py")
      return
    end

    local data = dlg.data
    local w, h = sizeFromCombo(data.size)
    local stamp = tostring(os.time())
    local promptFile = tmpfile("sd_prompt.txt")
    local negFile = tmpfile("sd_negative.txt")
    local outFile = tmpfile("sd_output_" .. stamp .. ".png")
    local doneFile = tmpfile("sd_done_" .. stamp .. ".flag")
    local logFile = tmpfile("sd_run.log")

    writeText(promptFile, data.prompt)
    writeText(negFile, data.negative)

    local mode = data.mode
    local curlCmd

    if mode == "Animate Current Sprite" then
      local spr = app.activeSprite
      if not spr then
        app.alert("Open a sprite first.")
        return
      end
      local inFile = tmpfile("sd_input.png")
      spr:saveCopyAs(inFile)

      curlCmd = string.format(
        'curl -s -X POST %s/animate -F "prompt=<%s" -F "negative_prompt=<%s" ' ..
        '-F "strength=%.2f" -F "steps=%d" -F "guidance_scale=%.2f" -F "seed=%d" ' ..
        '-F "pixel_size=%d" -F "colors=%d" -F "dither=%d" -F "frames=%d" -F "image=@%s" -o "%s"',
        SERVER, promptFile, negFile, data.strength / 100.0, data.steps, data.cfg / 10.0,
        data.seed, data.pixelsize, data.colors, data.dither and 1 or 0, data.frames, inFile, outFile
      )
    elseif mode == "Image -> Image (current, new layer)" then
      local spr = app.activeSprite
      if not spr then
        app.alert("Open a sprite first.")
        return
      end
      local inFile = tmpfile("sd_input.png")
      spr:saveCopyAs(inFile)

      curlCmd = string.format(
        'curl -s -X POST %s/img2img -F "prompt=<%s" -F "negative_prompt=<%s" ' ..
        '-F "strength=%.2f" -F "steps=%d" -F "guidance_scale=%.2f" -F "seed=%d" ' ..
        '-F "pixel_size=%d" -F "colors=%d" -F "dither=%d" -F "image=@%s" -o "%s"',
        SERVER, promptFile, negFile, data.strength / 100.0, data.steps, data.cfg / 10.0,
        data.seed, data.pixelsize, data.colors, data.dither and 1 or 0, inFile, outFile
      )
    else
      curlCmd = string.format(
        'curl -s -X POST %s/generate -F "prompt=<%s" -F "negative_prompt=<%s" ' ..
        '-F "width=%d" -F "height=%d" -F "steps=%d" -F "guidance_scale=%.2f" ' ..
        '-F "seed=%d" -F "pixel_size=%d" -F "colors=%d" -F "dither=%d" -o "%s"',
        SERVER, promptFile, negFile, w, h, data.steps, data.cfg / 10.0,
        data.seed, data.pixelsize, data.colors, data.dither and 1 or 0, outFile
      )
    end

    setBusy(true, "Starting...")
    runAsync(curlCmd, doneFile, logFile)

    spinIdx = 1
    timer = Timer{
      interval = 0.5,
      ontick = function()
        spinIdx = (spinIdx % #SPINNER) + 1
        if app.fs.isFile(doneFile) then
          timer:stop()
          timer = nil
          setBusy(false, "Done")
          importResult(outFile, mode, data.prompt, data)
        else
          dlg:modify{ id = "status", text = "Generating " .. SPINNER[spinIdx] }
        end
      end
    }
    timer:start()
  end
}

dlg:button{ id = "close", text = "Close" }

dlg:show{ wait = false }
