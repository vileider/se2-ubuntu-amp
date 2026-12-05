using System;
using System.IO;
using System.Runtime.InteropServices;

namespace Y51_SE2Online.KeenNetcode;

internal static unsafe class LinuxHavokBridge
{
    private static nint s_library;
    private static delegate* unmanaged[Cdecl]<int, nint, nint> s_forward;
    private static delegate* unmanaged[Cdecl]<int, nint, nint> s_callback;
    private static delegate* unmanaged[Cdecl]<nint, nuint, int, uint*, int> s_allowWrite;
    private static delegate* unmanaged[Cdecl]<nint, nuint, uint, void> s_restore;
    private static delegate* unmanaged[Cdecl]<void> s_cleanupWorker;

    internal static nint GetImage()
    {
        if (RuntimeInformation.ProcessArchitecture != Architecture.X64)
            return 0;

        string bridgePath = Environment.GetEnvironmentVariable("SE2_HAVOK_LINUX_BRIDGE");
        if (string.IsNullOrWhiteSpace(bridgePath))
        {
            // Pulsar can load the managed assembly from memory. AMP starts the
            // game from Game2 and selects the complete release through its DLL path.
            var runtime = Directory.GetParent(Environment.CurrentDirectory);
            if (runtime == null) return 0;
            string plugin = Path.Combine(runtime.FullName, "Plugin", "Y51_SE2Online.dll");
            if (!File.Exists(plugin)) return 0;
            var selected = File.ResolveLinkTarget(plugin, returnFinalTarget: true);
            bridgePath = Path.Combine(Path.GetDirectoryName(selected?.FullName ?? plugin), "libY51.Havok.Linux.so");
            if (!File.Exists(bridgePath)) return 0;
        }
        if (s_library == 0)
        {
            nint library = NativeLibrary.Load(bridgePath);
            try
            {
                s_forward = (delegate* unmanaged[Cdecl]<int, nint, nint>)Export(library, "forward");
                s_callback = (delegate* unmanaged[Cdecl]<int, nint, nint>)Export(library, "callback");
                s_allowWrite = (delegate* unmanaged[Cdecl]<nint, nuint, int, uint*, int>)Export(library, "allow_write");
                s_restore = (delegate* unmanaged[Cdecl]<nint, nuint, uint, void>)Export(library, "restore");
                s_cleanupWorker = (delegate* unmanaged[Cdecl]<void>)Export(library, "cleanup_worker");
                Export(library, "image");
                s_library = library;
            }
            catch
            {
                NativeLibrary.Free(library);
                throw;
            }
        }

        string wrapper = Environment.GetEnvironmentVariable("SE2_PHYSICS_LIBRARY");
        if (string.IsNullOrWhiteSpace(wrapper))
            wrapper = Path.Combine(Environment.GetEnvironmentVariable("SE2_NATIVE_DIR") ?? "", "libVRage.Physics.Native.so");
        var getImage = (delegate* unmanaged[Cdecl]<byte*, nint>)Export(s_library, "image");
        byte[] path = System.Text.Encoding.UTF8.GetBytes(wrapper + '\0');
        fixed (byte* value = path) return getImage(value);
    }

    private static nint Export(nint library, string name) => NativeLibrary.GetExport(library, "y51_havok_linux_" + name);

    internal static nint Forward(int index, nint target)
        => target == 0 ? 0 : Require(s_forward(index, target));

    internal static nint Callback(int index, nint target) => Require(s_callback(index, target));

    private static nint Require(nint pointer)
        => pointer != 0 ? pointer : throw new InvalidOperationException("Unsupported Linux Havok bridge target.");

    internal static bool AllowWrite(nint address, nuint size, bool executable, out uint oldProtection)
    {
        uint previous;
        bool allowed = s_allowWrite(address, size, executable ? 1 : 0, &previous) != 0;
        oldProtection = allowed ? previous : 0;
        return allowed;
    }

    internal static void Restore(nint address, nuint size, uint previous) => s_restore(address, size, previous);

    internal static void CleanupWorker() => s_cleanupWorker();
}
