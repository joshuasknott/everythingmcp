// Self-contained ACP test process for the disposable Linux packaging check.
package main

import (
    "encoding/json"
    "fmt"
    "os"
    "strings"
    "time"
)

type Data = map[string]any

func require(ok bool) {
    if !ok { os.Exit(2) }
}

func main() {
    require(os.Getuid() == 65534 && os.Getgid() == 65534 && os.Getenv("HOME") == "/tmp")
    require(os.Getenv("HITCH_TEST_SECRET") == "" && os.Getenv("DOCKER_HOST") == "")
    _, err := os.Stat("/var/run/docker.sock")
    require(os.IsNotExist(err))
    net, err := os.ReadDir("/sys/class/net")
    require(err == nil && len(net) == 1 && net[0].Name() == "lo")
    status, err := os.ReadFile("/proc/self/status")
    require(err == nil && strings.Contains(string(status),"CapEff:\t0000000000000000"))
    require(strings.Contains(string(status),"NoNewPrivs:\t1"))
    _, err = os.Stat("/tmp/example")
    require(os.IsNotExist(err))
    require(os.WriteFile("/tmp/example",[]byte("test"),0600) == nil)
    require(os.WriteFile("/outside",[]byte("test"),0600) != nil)
    reader := json.NewDecoder(os.Stdin)
    writer := json.NewEncoder(os.Stdout)
    for {
        var req Data
        if reader.Decode(&req) != nil { return }
        params := req["params"].(map[string]any)
        var result Data
        switch req["method"] {
        case "initialize":
            result = Data{"protocolVersion":1,"agentCapabilities":Data{}}
        case "session/new":
            require(params["cwd"]=="/tmp" && len(params["mcpServers"].([]any))==0)
            result = Data{"sessionId":"local-session"}
        case "session/prompt":
            text := params["prompt"].([]any)[0].(map[string]any)["text"].(string)
            update := Data{"sessionUpdate":"agent_message_chunk",
                           "content":Data{"type":"text","text":fmt.Sprintf("offline reply %s",text)}}
            writer.Encode(Data{"jsonrpc":"2.0","method":"session/update",
                               "params":Data{"sessionId":"local-session","update":update}})
            if text == "wait" { time.Sleep(2*time.Minute) }
            result = Data{"stopReason":"end_turn"}
        default:
            return
        }
        writer.Encode(Data{"jsonrpc":"2.0","id":req["id"],"result":result})
    }
}
