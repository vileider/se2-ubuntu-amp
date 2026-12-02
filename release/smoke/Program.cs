using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.Loader;

var plugin = Path.GetFullPath(args[0]);
var game = Path.GetFullPath(args[1]);
var version = args[2];
AssemblyLoadContext.Default.Resolving += (context, name) =>
{
    foreach (var directory in new[] { plugin, game })
    {
        var path = Path.Combine(directory, name.Name + ".dll");
        if (File.Exists(path)) return context.LoadFromAssemblyPath(path);
    }
    return null;
};
var assembly = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(plugin, "Y51_SE2Online.dll"));
if (assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion != version)
    throw new InvalidDataException($"Unexpected Y51 version (expected {version})");

MethodInfo Require(string type, string name)
{
    var flags = BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic;
    var method = assembly.GetType("Y51_SE2Online.Dedicated." + type, true)!.GetMethod(name, flags)
        ?? throw new MissingMethodException(type, name);
    RuntimeHelpers.PrepareMethod(method.MethodHandle);
    return method;
}

Require("HeadlessEngine", "AddHeadlessPlatform");
Require("DedicatedRuntime", "CheckCommand");
Require("DedicatedRuntime", "RunCommand");
Require("DedicatedRuntime", "SaveNow");
var trace = Require("ServerPerf", "PlatformTraceFields");
if (OperatingSystem.IsLinux() && !((string)trace.Invoke(null, null)!).Contains("\"cpu\":null"))
    throw new InvalidOperationException("Linux profiler compatibility check failed");
Console.WriteLine($"Verified Y51 {version}, headless platform, command and save methods on {Environment.OSVersion.Platform}.");
