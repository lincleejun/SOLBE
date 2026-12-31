// The command line of solbe-film: each flag or value is taken out as it is read, so what is left is the input file.
// A new option is one line in main.swift (let x = args.flag("--x")) and one in the header comment there.
import Foundation

func die(_ message: String) -> Never {
    FileHandle.standardError.write(Data(("solbe-film: " + message + "\n").utf8))
    exit(1)
}

struct Arguments {
    var rest = Array(CommandLine.arguments.dropFirst())

    mutating func flag(_ name: String) -> Bool {
        guard let i = rest.firstIndex(of: name) else { return false }
        rest.remove(at: i)
        return true
    }
    mutating func value(_ name: String) -> String? {
        guard let i = rest.firstIndex(of: name) else { return nil }
        guard i + 1 < rest.count else { die("\(name) needs a value") }
        let v = rest[i + 1]
        rest.removeSubrange(i...i + 1)
        return v
    }
    mutating func number(_ name: String) -> Double? {
        guard let v = value(name) else { return nil }
        guard let d = Double(v) else { die("\(name) needs a number, got '\(v)'") }
        return d
    }
}
