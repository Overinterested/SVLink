package edu.sysu.pmglab.sdfa.command;

import edu.sysu.pmglab.commandparser.CommandOption;
import edu.sysu.pmglab.commandparser.CommandParser;
import java.util.Arrays;

/**
 * 分派 SDFA 顶层命令，子命令自行解释后续参数和帮助选项。
 * @author Wenjie Peng
 */
public class SDFAProgram {
    /** 创建无实例状态的命令入口。 */
    public SDFAProgram() { }

    /**
     * 解析命令名及别名，按原顺序传递所有子命令参数。无参数时打印用法。
     * @param args 顶层命令及其选项，也可为 {@code null}。
     * @throws IllegalStateException 命令未知或子命令执行失败，保留原始异常。
     */
    public static void main(String[] args) {
        if (args == null || args.length == 0 || "--help".equals(args[0]) || "-h".equals(args[0])) {
            printUsage();
            return;
        }
        String command = args[0].toLowerCase();
        try {
            CommandParser parser = new CommandParser().addOptions(
                    CommandOption.flag("vcf2sdf").build(), CommandOption.flag("sdf2vcf").build(),
                    CommandOption.flag("sdf-concat", "concat").build(), CommandOption.flag("sdf-view", "view").build(),
                    CommandOption.flag("merge").build(), CommandOption.flag("annotate").build(),
                    CommandOption.flag("annotate-ecc").build(), CommandOption.flag("resource-build").build());
            // 顶层帮助只接受上面两个原始拼写，不能将大写的未知命令解释为帮助。
            if (command.isEmpty() || !parser.contains(command) || "--help".equals(command) || "-h".equals(command)) {
                throw new IllegalArgumentException("Unknown command: " + args[0]);
            }
            String name = parser.parse(command).passedOptions().iterator().next().name();
            String[] commandArgs = Arrays.copyOfRange(args, 1, args.length);
            switch (name) {
                case "vcf2sdf":
                    VCF2SDFProgram.main(commandArgs);
                    return;
                case "sdf2vcf":
                    SDF2VCFProgram.main(commandArgs);
                    return;
                case "sdf-concat":
                    SDFConcatProgram.main(commandArgs);
                    return;
                case "sdf-view":
                    SDFViewProgram.main(commandArgs);
                    return;
                case "merge":
                    MergeProgram.main(commandArgs);
                    return;
                case "annotate":
                    AnnotationProgram.main(commandArgs);
                    return;
                case "annotate-ecc":
                    AnnotateEccProgram.main(commandArgs);
                    return;
                case "resource-build":
                    edu.sysu.pmglab.sdfa.resource.AnnotationResourceBuildProgram.main(commandArgs);
                    return;
                default:
                    throw new IllegalArgumentException("Unknown command: " + args[0]);
            }
        } catch (Exception e) {
            throw new IllegalStateException("Failed to execute command " + args[0], e);
        }
    }

    /** 输出顶层调用格式和可用命令。 */
    private static void printUsage() {
        System.out.println("Usage: sdfa <command> [options]");
        System.out.println("Commands: vcf2sdf, sdf2vcf, sdf-concat, sdf-view, merge, annotate, annotate-ecc, resource-build");
    }
}
