-- kth/kth-metadata.lua

local KTHMetadata = {}

KTHMetadata.thesisData = {
  abstracts = {},
  keywords = {}
}

local function get_output_dir()
  local outdir = os.getenv("TEXMF_OUTPUT_DIRECTORY")
  if outdir and outdir ~= "" then
    return outdir:gsub("/+$", "") .. "/"
  end
  return ""
end

local function open_input_file(filename)
  local candidates = {
    get_output_dir() .. filename,
    filename
  }
  for _, path in ipairs(candidates) do
    local f = io.open(path, "r")
    if f then
      return f
    end
  end
  if kpse and kpse.find_file then
    local resolved = kpse.find_file(filename)
    if resolved then
      return io.open(resolved, "r")
    end
  end
  return nil
end

function KTHMetadata.set_data(keys, value)
  local t = KTHMetadata.thesisData
  for i = 1, #keys - 1 do
    local key = keys[i]
    if not t[key] then t[key] = {} end
    t = t[key]
  end
  t[keys[#keys]] = value
end

function KTHMetadata.set_data_from_macro(keys, macroname)
  local value = tex.get_macro(macroname)
  KTHMetadata.set_data(keys, value)
end

function KTHMetadata.add_data_from_file(category, lang, filename)
  local file = open_input_file(filename)
  if not file then return end
  local content = file:read("*a")
  file:close()

  if not KTHMetadata.thesisData[category] then KTHMetadata.thesisData[category] = {} end
  KTHMetadata.thesisData[category][lang] = content
end

function KTHMetadata.write_json_file()
  local dkjson = require("kth.dkjson")

  local keyorder = {
    "Author1", "Author2", "Course Info", "Degree1", "Degree2", "Title", "Alternative title",
    "Title in plain text", "Alternative title in plain text",
    "Supervisor1", "Supervisor2", "Supervisor3", "Supervisor4", "Supervisor5",
    "Opponents",
    "National Subject Categories", "SDGs",
    "Other information", "Series", "ISBN", "Copyrightleft", "Presentation",
    "abstracts", "keywords"
  }

  local jsonString = dkjson.encode(KTHMetadata.thesisData, { indent = true, keyorder = keyorder })
  local out_path = get_output_dir() .. "fordiva.json"

  local outputFile = io.open(out_path, "w")
  if outputFile then
    outputFile:write(jsonString)
    outputFile:close()
  end
end

return KTHMetadata
